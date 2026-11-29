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
        # Parallel first, as requested. The serial control uses the same
        # instance, inputs, hashing and GPU loader. Cache eviction is advisory.
        for workers in (3,1):
            emit(phase="local_copy",workers=workers)
            round_start=time.monotonic()
            with tempfile.TemporaryDirectory(prefix=f"copy-{workers}-",dir=root) as wd:
                work=pathlib.Path(wd)
                keys=("index","correct","verify")
                paths={k:work/sources[k][0]["file"] for k in keys}
                def copy_one(k):return local_copy(*sources[k],paths[k])
                t=time.monotonic()
                if workers==1:
                    copies=[copy_one(k) for k in keys]
                else:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        copies=list(pool.map(copy_one,keys))
                copy_wall=round(time.monotonic()-t,3)
                emit(phase="gpu_load",workers=workers,copy_wall_seconds=copy_wall)
                # The previous full benchmark loads Index then Hy-MT3,
                # releases both, then loads Qwen on GPU 0.
                t=time.monotonic()
                with ExitStack() as stack:
                    index=stack.enter_context(Model(server,engine,paths["index"],0,18080,work))
                    correct=stack.enter_context(Model(server,engine,paths["correct"],1,18081,work))
                    models=[index.info,correct.info]
                    dual=gpu_stats()
                with Model(server,engine,paths["verify"],0,18082,work) as verifier:
                    models.append(verifier.info)
                    load_wall=round(time.monotonic()-t,3)
                final=gpu_stats()
                row={"workers":workers,"copies":copies,"models":models,"copy_wall_seconds":copy_wall,"load_wall_seconds":load_wall,"model_load_seconds_sum":round(sum(m["load_seconds"] for m in models),3),"copy_plus_load_seconds":round(copy_wall+load_wall,3),"round_elapsed_seconds":round(time.monotonic()-round_start,3),"dual_gpu_snapshot":dual,"final_gpu_snapshot":final}
                rounds.append(row);emit(load_benchmark_round=row)
        report={"kind":"local_copy_and_gpu_load_only","run_id":EXPECTED_RUN,"rounds":rounds,"inference_requests":0,"shared_prepare_seconds":shared_prepare_seconds,"elapsed_seconds":round(time.monotonic()-start,3),"order":"parallel_then_serial"}
        pathlib.Path("/kaggle/working/ro-kaggle-load-report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
        emit(load_benchmark_complete=True)
try:run_load_benchmark()
except Exception as e:
    code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
    emit(test_failed=code)
    raise RuntimeError(code) from None
