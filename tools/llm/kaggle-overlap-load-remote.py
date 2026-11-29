"""Compare only local copy and actual GPU model readiness. Shared loader is prepended."""
def cache_drop_advisory(f):
    try:
        os.posix_fadvise(f.fileno(),0,0,os.POSIX_FADV_DONTNEED)
        return True
    except (AttributeError,OSError):
        return False

def local_copy(a,src,dst):
    start=time.monotonic();last=start;size=0;h=hashlib.sha256()
    emit(copy_started=a["name"])
    with src.open("rb") as f,dst.open("xb") as out:
        advised=cache_drop_advisory(f)
        while data:=f.read(8*1024**2):
            out.write(data);h.update(data);size+=len(data)
            now=time.monotonic()
            if now-last>=30 and size<a["size"]:
                copy_progress(a["name"],size,a["size"],now-start);last=now
    digest=h.hexdigest()
    assert size==dst.stat().st_size==a["size"] and digest==a["sha256"],"KAGGLE_LOCAL_COPY_MISMATCH"
    with dst.open("rb") as f:assert f.read(4)==b"GGUF","MODEL_MAGIC_INVALID"
    elapsed=time.monotonic()-start
    copy_progress(a["name"],size,a["size"],elapsed,verified=True)
    return {"key":a["key"],"name":a["name"],"bytes":size,"sha256":digest,"seconds":round(elapsed,3),"source_cache_drop_advisory":advised}

def run_load_benchmark():
    start=time.monotonic()
    for attempt in range(4):
        try:
            gpu=gpu_stats()
            if len(gpu)==2:break
        except RuntimeError as e:
            if str(e)!="CUDA_GPU_NOT_VISIBLE" or attempt==3:raise
        time.sleep(10)
    assert len(gpu)==2 and all("T4" in g["name"] for g in gpu.values()),"EXPECTED_TWO_T4"
    emit(gpus=gpu)
    base=pathlib.Path("/tmp")
    required=sum(a["size"] for m in EXPECTED_CACHE for a in m["assets"] if a["kind"]=="model")+4*1024**3
    free=shutil.disk_usage(base).free
    emit(local_disk_free_bytes=free,required_bytes=required,filesystems=subprocess.run(["df","-T","/kaggle/input",str(base)],capture_output=True,text=True,check=True).stdout.strip())
    assert free>required,"DISK_SPACE_INSUFFICIENT"
    rounds=[]
    with tempfile.TemporaryDirectory(prefix="ro-load-benchmark-",dir=base) as td:
        root=pathlib.Path(td);engine=root/"engine";engine.mkdir();sources={}
        for m in EXPECTED_CACHE:
            found=list(pathlib.Path("/kaggle/input").rglob("ro-cache-"+m["group"]+".json"))
            assert len(found)==1,"KAGGLE_CACHE_MANIFEST_NOT_MOUNTED"
            assert json.loads(found[0].read_text())=={k:v for k,v in m.items() if k!="ref"},"KAGGLE_CACHE_MANIFEST_MISMATCH"
            for a in m["assets"]:
                p=found[0].parent/a["file"]
                assert p.is_file() and p.stat().st_size==a["size"],"KAGGLE_CACHE_SIZE_MISMATCH"
                if a["kind"]=="model":
                    sources[a["key"]]=(a,p)
                else:
                    with p.open("rb") as f:assert hashlib.file_digest(f,"sha256").hexdigest()==a["sha256"],"KAGGLE_CACHE_HASH_MISMATCH"
                    if a["kind"] in ("llama","cudart"):
                        with tarfile.open(p,"r:*") as tf:tf.extractall(engine,filter="data")
        assert set(sources)=={"index","correct","verify"},"MODELS_MISSING"
        server=next(engine.rglob("llama-server"));server.chmod(server.stat().st_mode|0o100)
        shared_prepare_seconds=round(time.monotonic()-start,3)
        # Start all copies together, and load each of the first two models
        # immediately after its own verified copy. Keep both resident for the
        # separate split-Qwen probe, then load Qwen on one GPU as a control.
        with tempfile.TemporaryDirectory(prefix="overlap-",dir=root) as wd:
            work=pathlib.Path(wd);keys=("index","correct","verify")
            paths={k:work/sources[k][0]["file"] for k in keys}
            t0=time.monotonic()
            def copy_one(k):
                t=time.monotonic()
                r=local_copy(*sources[k],paths[k])
                return {**r,"start_seconds":round(t-t0,3),"end_seconds":round(time.monotonic()-t0,3)}
            with ThreadPoolExecutor(max_workers=3) as copier,ThreadPoolExecutor(max_workers=2) as loader,ExitStack() as stack:
                jobs={k:copier.submit(copy_one,k) for k in keys}
                def load_one(k,gpu,port):
                    jobs[k].result()
                    t=time.monotonic()
                    m=Model(server,engine,paths[k],gpu,port,work)
                    m.__enter__()
                    return m,{"key":k,"start_seconds":round(t-t0,3),"end_seconds":round(time.monotonic()-t0,3)}
                loads=[loader.submit(load_one,"index",0,18080),loader.submit(load_one,"correct",1,18081)]
                models=[];spans=[];errors=[]
                # Register every successfully entered model even if another
                # worker failed, so all GPU processes are always released.
                for job in loads:
                    try:
                        m,span=job.result()
                        stack.callback(m.__exit__,None,None,None)
                        models.append(m.info);spans.append(span)
                    except BaseException as e:errors.append(e)
                if errors:raise errors[0]
                copies=[jobs[k].result() for k in keys]
                pair_ready=round(time.monotonic()-t0,3)
                dual=gpu_stats()
                emit(phase="split_probe",pair_ready_seconds=pair_ready,dual_gpu_snapshot=dual)
                probe_start=time.monotonic()
                probe={"status":"failed","split":"60,40","before_snapshot":dual}
                try:
                    with Model(server,engine,paths["verify"],0,18083,work,split="60,40") as qwen:
                        probe.update(status="loaded",model=qwen.info,all_three_snapshot=gpu_stats(),all_three_ready_seconds=round(time.monotonic()-t0,3))
                except Exception as e:
                    code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
                    probe["failure"]=code
                probe["after_snapshot"]=gpu_stats()
                probe_duration=time.monotonic()-probe_start
                probe["elapsed_seconds"]=round(probe_duration,3)
                emit(split_probe=probe)
            single_start=time.monotonic()
            with Model(server,engine,paths["verify"],0,18082,work) as verifier:
                models.append(verifier.info)
                single_ready=time.monotonic()
                spans.append({"key":"verify","start_seconds":round(single_start-t0,3),"end_seconds":round(single_ready-t0,3)})
            final=gpu_stats()
            overlap=max(0,min(spans[0]["end_seconds"],spans[1]["end_seconds"])-max(spans[0]["start_seconds"],spans[1]["start_seconds"]))
            copy_wall=max(c["end_seconds"] for c in copies)
            row={"workers":3,"mode":"parallel_copy_and_load","copies":copies,"models":models,"load_spans":spans,"copy_wall_seconds":copy_wall,"load_wall_seconds":round(single_ready-t0-probe_duration-min(s["start_seconds"] for s in spans),3),"model_load_seconds_sum":round(sum(m["load_seconds"] for m in models),3),"ready_wall_seconds_excluding_split_probe":round(single_ready-t0-probe_duration,3),"pair_ready_seconds":pair_ready,"dual_load_overlap_seconds":round(overlap,3),"copy_load_overlap_seconds":round(max(0,copy_wall-min(s["start_seconds"] for s in spans)),3),"split_probe":probe,"dual_gpu_snapshot":dual,"final_gpu_snapshot":final,"round_elapsed_seconds":round(time.monotonic()-t0,3)}
            rounds.append(row);emit(load_benchmark_round=row)
        report={"kind":"local_copy_and_gpu_load_only","run_id":EXPECTED_RUN,"rounds":rounds,"inference_requests":0,"shared_prepare_seconds":shared_prepare_seconds,"elapsed_seconds":round(time.monotonic()-start,3),"order":"parallel_copy_overlap_load_then_split_probe_and_single_control"}
        pathlib.Path("/kaggle/working/ro-kaggle-load-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        emit(load_benchmark_complete=True)
try:run_load_benchmark()
except Exception as e:
    code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
    emit(test_failed=code)
    raise RuntimeError(code) from None
