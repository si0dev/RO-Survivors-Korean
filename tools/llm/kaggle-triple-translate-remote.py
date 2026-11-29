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

        sources_cache=sources
        import pipeline
        pipeline.translate_one=pipeline.contract.translate_one
        pipeline.TranslationFailure=pipeline.contract.TranslationFailure
        pipeline.review_one=pipeline.load("colab-review").review_one
        sources=["Increases Discovery by 8%.","Deals 120% ATK damage.","Restores 15% HP.","Your next level-up grants 2 points.","Sort by arrival.","Reduces damage taken by 10%.","Deals {damage} damage to nearby enemies.","+2 s of poison","Increases MATK by 12%.","Gain 5 HP every second.","Increases movement speed by 20%.","Deals 50% ATK damage to nearby enemies."]
        # Fixed synthetic benchmark; no production translation data is rewritten.
        templates=[
            "Increases ATK by {n}%.",
            "Reduces skill cooldown by {n}%.",
            "Restores {n} HP when defeating an enemy.",
            "Deals {n}% MATK damage to all enemies in range.",
            "Increases movement speed by {n}% while HP is below 30%.",
            "Gain {n} Zeny every second.",
            "Reduces damage from ranged attacks by {n}%.",
            "Increases the chance of a critical hit by {n}%.",
            "+{n} s of poison",
            "Increases maximum SP by {n}.",
            "When HP is full, increase ATK by {n}%.",
            "Every 5 seconds, recover {n}% of maximum HP.",
            "For each defeated enemy, gain {n} EXP.",
            "Increases the area of this skill by {n}%.",
            "The next attack deals {n}% more damage.",
            "Does not trigger if fewer than {n} enemies are nearby.",
            "Applies a shield equal to {n}% of maximum HP.",
            "Summons {n} projectiles that deal {damage} damage each.",
            "The effect lasts {n} seconds and cannot stack.",
            "After taking damage, recover {n} HP over 3 seconds."
        ]
        for n in (1,2,3,5,8,10,12,15,20,25):
            for template in templates:
                source=template.replace("{n}",str(n))
                if source not in sources:
                    sources.append(source)
        sources=sources[:200]
        assert len(sources)==200 and len(set(sources))==200,"BENCHMARK_INPUT_INVALID"
        rows=[{"id":str(i+1),"source":s,"context":"RO Survivors game UI and skill descriptions","terms":pipeline.chain_terms(s)} for i,s in enumerate(sources)]

        result={"kind":"triple_resident_synthetic_200","run_id":EXPECTED_RUN,"input_count":len(rows),"gpus":gpu,"rows":[],"models":[]}
        import threading
        lock=threading.Lock()
        spans=[]
        def timed(stage,row,fn,model):
            t=time.monotonic();value=fn(row,model.base);end=time.monotonic()
            with lock:spans.append({"stage":stage,"id":row["id"],"start":t-start,"end":end-start})
            emit(stage=stage,id=row["id"],status=value.get("status","VERDICT"),gpu=model.gpu)
            return value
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
                inference_start=time.monotonic()
                def translate(row):
                    v=timed("index",row,pipeline.index_task,index)
                    return {**row,"draft":v["value"],"index_status":v["status"]}
                def correct_after(f):
                    row=f.result()
                    if row["index_status"]=="COMPLETED" and row["draft"]:
                        v=timed("correct",row,pipeline.correct_task,correct)
                        return {**row,"corrected":v["value"],"correction_status":v["status"]}
                    return {**row,"corrected":"","correction_status":"SKIPPED"}
                def verify_after(f):
                    row=f.result()
                    if row["index_status"]!="COMPLETED" or not row["draft"]:
                        verdict={"original":"SKIPPED","corrected":"SKIPPED"}
                    else:
                        verdict=timed("verify",{**row,"candidate":row["corrected"]},pipeline.verify_task,verifier)
                    return {**row,"verdict":verdict,"checks":{"original":pipeline.quality_checks(row["source"],row["draft"],row["terms"]),"corrected":pipeline.quality_checks(row["source"],row["corrected"],row["terms"])},"selection":pipeline.choose(row,verdict)}
                # Each stage uses one worker, as in the baseline. Future
                # dependencies preserve per-row ordering while allowing overlap.
                with ThreadPoolExecutor(max_workers=1) as translator,ThreadPoolExecutor(max_workers=1) as corrector,ThreadPoolExecutor(max_workers=1) as reviewer:
                    ts=[translator.submit(translate,row) for row in rows]
                    cs=[corrector.submit(correct_after,f) for f in ts]
                    vs=[reviewer.submit(verify_after,f) for f in cs]
                    for i,f in enumerate(vs,1):
                        result["rows"].append(f.result())
                        if i%20==0:emit(translation_progress=i,total=200,gpus=gpu_stats())
                result["inference_wall_seconds"]=round(time.monotonic()-inference_start,3)
                result["after_inference_snapshot"]=gpu_stats()
            result["final_gpu_snapshot"]=gpu_stats()
        result["shared_prepare_seconds"]=shared_prepare_seconds
    result["elapsed_seconds"]=round(time.monotonic()-start,3)
    result["spans"]=spans
    result["verified"]=sum(r["selection"]["status"]=="MODEL_VERIFIED" for r in result["rows"])
    result["stage_metrics"]={}
    for stage in ("index","correct","verify"):
        ss=[s for s in spans if s["stage"]==stage]
        result["stage_metrics"][stage]={"calls":len(ss),"inference_seconds":round(sum(s["end"]-s["start"] for s in ss),3),"wall_seconds":round(max(s["end"] for s in ss)-min(s["start"] for s in ss),3) if ss else 0}
    events=sorted({v for s in spans for v in (s["start"],s["end"])})
    counts={1:0,2:0,3:0}
    for left,right in zip(events,events[1:]):
        n=len({s["stage"] for s in spans if s["start"]<=left and s["end"]>=right})
        if n:counts[n]+=right-left
    result["stage_overlap_seconds"]={str(k):round(v,3) for k,v in counts.items()}
    result["status_counts"]={stage:{status:sum(r[key]==status for r in result["rows"]) for status in ("COMPLETED","ERROR","SKIPPED")} for stage,key in (("index","index_status"),("correct","correction_status"))}
    result["status_counts"]["verify"]={status:sum(status in r["verdict"].values() for r in result["rows"]) for status in ("ACCEPT","REJECT","SKIPPED","ERROR","UNSURE")}
    result["status_counts"]["verify"]["other"]=sum(any(v not in ("ACCEPT","REJECT","SKIPPED") for v in r["verdict"].values()) for r in result["rows"])
    pathlib.Path("/kaggle/working/ro-kaggle-triple-report.json").write_text(json.dumps(result,ensure_ascii=False))
    emit(test_complete=True,rows=len(result["rows"]),verified=result["verified"],seconds=result["elapsed_seconds"])
try:run_translation_benchmark()
except Exception as e:
    code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
    emit(test_failed=code)
    raise RuntimeError(code) from None
