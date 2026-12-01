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

def run_translation_benchmark():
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

        sources_cache=sources
        rows=EXPECTED_ROWS
        result={"kind":"production_translation","run_id":EXPECTED_RUN,"input_count":len(rows),"gpus":gpu,"rows":[],"models":[]}
        with tempfile.TemporaryDirectory(prefix="triple-resident-",dir=root) as wd:
            work=pathlib.Path(wd);keys=("index","correct","verify")
            paths={k:work/sources_cache[k][0]["file"] for k in keys}
            t0=time.monotonic()
            def copy_one(k):
                t=time.monotonic()
                r=local_copy(*sources_cache[k],paths[k])
                return {**r,"start_seconds":round(t-t0,3),"end_seconds":round(time.monotonic()-t0,3)}
            with ThreadPoolExecutor(max_workers=3) as copier,ThreadPoolExecutor(max_workers=2) as loader,ExitStack() as stack:
                jobs={k:copier.submit(copy_one,k) for k in keys}
                def load_one(k,gpu,port):
                    jobs[k].result()
                    m=Model(server,engine,paths[k],gpu,port,work)
                    m.__enter__()
                    return m
                loads=[loader.submit(load_one,"index",0,18080),loader.submit(load_one,"correct",1,18081)]
                models=[];errors=[]
                for job in loads:
                    try:
                        m=job.result();stack.callback(m.__exit__,None,None,None);models.append(m)
                    except BaseException as e:errors.append(e)
                if errors:raise errors[0]
                index,correct=models
                result["copies"]=[jobs[k].result() for k in keys]
                result["copy_wall_seconds"]=max(c["end_seconds"] for c in result["copies"])
                result["pair_ready_seconds"]=round(time.monotonic()-t0,3)
                verifier=stack.enter_context(Model(server,engine,paths["verify"],0,18083,work,split="60,40"))
                result["models"]=[m.info for m in (index,correct,verifier)]
                result["all_three_ready_seconds"]=round(time.monotonic()-t0,3)
                result["all_three_snapshot"]=gpu_stats()
                emit(phase="all_three_ready",seconds=result["all_three_ready_seconds"],gpu=result["all_three_snapshot"])
                import supervisor
                bases={k:m.base for k,m in zip(keys,(index,correct,verifier))}
                call=lambda stage,payload:supervisor.model_call(stage,payload,bases)
                if EXPECTED_SMOKE:
                    from supervisor_smoke import FaultProbe
                    call=FaultProbe(call,emit)
                for wave in supervisor.rounds(rows,call,emit):
                    yield {"kind":"supervised_wave","run_id":EXPECTED_RUN,"input_count":len(rows),
                           "models":result["models"],"copies":result["copies"],"gpus":gpu,**wave}
            emit(final_gpu_snapshot=gpu_stats())
    emit(gpu_elapsed_seconds=round(time.monotonic()-start,3),test_complete=True)
RO_ROUNDS=run_translation_benchmark()
