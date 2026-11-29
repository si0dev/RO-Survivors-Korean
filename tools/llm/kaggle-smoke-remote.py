"""Isolated Kaggle test. No production writes."""
import os,sys,time,json,hashlib,subprocess,tempfile,pathlib,tarfile,shutil,re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import requests

def emit(**kw):
    print(json.dumps(kw,ensure_ascii=False),flush=True)

GPU_BACKEND=None
def smi(fields,kind="gpu"):
    p=subprocess.run(["nvidia-smi","--query-"+kind+"="+fields,"--format=csv,noheader,nounits"],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=20)
    if p.returncode:
        raw=(p.stdout+p.stderr).lower()
        reasons=[k for k,v in {"nvml":"nvml","driver":"driver","no_devices":"no devices","unsupported_field":"not a valid field|invalid field|not supported","permission":"permission"}.items() if re.search(v,raw)]
        emit(gpu_query_failed=kind,returncode=p.returncode,reasons=reasons)
        raise RuntimeError("NVIDIA_SMI_QUERY_FAILED")
    return p.stdout

def gpu_stats():
    global GPU_BACKEND
    if GPU_BACKEND!="torch":
        try:
            raw=smi("index,name,uuid,memory.total,memory.used")
            result={int(i):{"name":n.strip(),"uuid":u.strip(),"total_mib":int(t),"used_mib":int(m)} for i,n,u,t,m in (x.split(",") for x in raw.strip().splitlines())}
            if result:
                GPU_BACKEND="smi"
                return result
        except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired):
            pass
    import torch
    count=torch.cuda.device_count()
    emit(cuda_device_count=count)
    if not count:
        raise RuntimeError("CUDA_GPU_NOT_VISIBLE")
    GPU_BACKEND="torch"
    result={}
    for i in range(count):
        free,total=torch.cuda.mem_get_info(i)
        result[i]={"name":torch.cuda.get_device_name(i),"uuid":None,"total_mib":total//1048576,"used_mib":(total-free)//1048576}
    return result

def copy_progress(name,size,total,elapsed,verified=False):
    percent=min(100.0,100*size/total) if total else 100.0
    speed=size/max(elapsed,0.001)
    remaining=max(0,total-size)/speed if speed else None
    def duration(seconds):
        if seconds is None:return "계산 중"
        seconds=int(round(seconds))
        minutes,seconds=divmod(seconds,60)
        hours,minutes=divmod(minutes,60)
        return (f"{hours}시간 " if hours else "")+f"{minutes}분 {seconds:02d}초"
    def amount(value):
        return f"{value/1024**3:.2f} GiB" if total>=1024**3 else f"{value/1024**2:.2f} MiB" if total>=1024**2 else f"{value/1024:.1f} KiB"
    filled=int(percent/5)
    bar="█"*filled+"░"*(20-filled)
    status="복사·검증 완료" if verified else "복사 중"
    print(f"[{status}] {name} | {bar} {percent:5.1f}% | {amount(size)} / {amount(total)} | 평균 {speed/1024**2:.1f} MiB/s | 경과 {duration(elapsed)}"+("" if verified else f" | 남은 시간 약 {duration(remaining)}"),flush=True)

def copy_drive(asset,dest,token):
    start=time.monotonic();h=hashlib.sha256();size=0;last=start
    if asset["kind"]=="model":
        print(f"[복사 시작] {asset['name']} | {asset['size']/1024**3:.2f} GiB",flush=True)
    with requests.get("https://www.googleapis.com/drive/v3/files/"+asset["id"],params={"alt":"media","supportsAllDrives":"true"},headers={"Authorization":"Bearer "+token},stream=True,timeout=(30,120)) as r:
        if r.status_code!=200: raise RuntimeError("DRIVE_DOWNLOAD_HTTP_"+str(r.status_code))
        with dest.open("wb") as f:
            for data in r.iter_content(8*1024*1024):
                if not data:continue
                f.write(data);h.update(data);size+=len(data)
                now=time.monotonic()
                if now-last>=30 and size<asset["size"]:
                    copy_progress(asset["name"],size,asset["size"],now-start);last=now
    assert size==asset["size"] and h.hexdigest()==asset["sha256"],"DRIVE_COPY_HASH_MISMATCH"
    elapsed=time.monotonic()-start
    copy_progress(asset["name"],size,asset["size"],elapsed,verified=True)
    result={"name":asset["name"],"bytes":size,"seconds":round(elapsed,2),"sha256":h.hexdigest()}
    emit(drive_verified=result)
    return result

class Model:
    def __init__(self,server,engine,model,gpu,port,root,split=None):
        self.gpu=gpu;self.port=port;self.base=f"http://127.0.0.1:{port}"
        self.model=model;self.root=root;self.server=server;self.engine=engine;self.proc=None;self.split=split
    def __enter__(self):
        try:
            baseline_all=gpu_stats()
            baseline=baseline_all[self.gpu]
            visible=os.environ.get("CUDA_VISIBLE_DEVICES","").split(",")
            def device_id(i):
                return baseline_all[i]["uuid"] or (visible[i] if i<len(visible) and visible[i].strip() else str(i))
            device=",".join(device_id(i) for i in (0,1)) if self.split else device_id(self.gpu)
            env=dict(os.environ,CUDA_VISIBLE_DEVICES=device,LD_LIBRARY_PATH=":".join(sorted({str(p.parent) for p in self.engine.rglob("*.so*")}))+":"+os.environ.get("LD_LIBRARY_PATH",""))
            help_result=subprocess.run([str(self.server),"--help"],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=45)
            if help_result.returncode:raise RuntimeError("ENGINE_HELP_FAILED")
            cmd=[str(self.server),"-m",str(self.model),"-ngl","all","--load-mode","none","-c","8192","-np","2","--host","127.0.0.1","--port",str(self.port)]
            for flag,args in (("--fit",["off"]),("--jinja",[]),("--reasoning",["off"]),("--log-verbosity",["4"])):
                if flag in help_result.stdout:cmd.extend([flag,*args])
            if self.split:
                assert "--split-mode" in help_result.stdout and "--tensor-split" in help_result.stdout,"ENGINE_SPLIT_UNSUPPORTED"
                cmd.extend(["--split-mode","layer","--tensor-split",self.split])
            self.logpath=self.root/("server-"+str(self.port)+".log")
            self.handle=self.logpath.open("w")
            start=time.monotonic()
            self.proc=subprocess.Popen(cmd,env=env,stdout=self.handle,stderr=subprocess.STDOUT)
            while time.monotonic()-start<300:
                if self.proc.poll() is not None:raise RuntimeError("ENGINE_START_FAILED")
                try:
                    if requests.get(self.base+"/health",timeout=3).status_code==200:break
                except requests.RequestException:pass
                time.sleep(2)
            else:raise RuntimeError("ENGINE_READY_TIMEOUT")
            off=re.findall(r"offloaded\s+(\d+)\s*/\s*(\d+)\s+layers\s+to\s+GPU",self.logpath.read_text(errors="replace"),re.I)
            assert off and off[-1][0]==off[-1][1] and int(off[-1][0])>0,"FULL_GPU_OFFLOAD_UNCONFIRMED"
            if self.split:
                after_all=gpu_stats()
                used_by_gpu={}
                method="process"
                try:
                    apps=smi("gpu_uuid,pid,used_gpu_memory","compute-apps")
                    for i in (0,1):
                        used_by_gpu[i]=sum(int(m) for u,p,m in (x.split(",") for x in apps.strip().splitlines()) if u.strip()==after_all[i]["uuid"] and int(p)==self.proc.pid)
                except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired):
                    used_by_gpu={}
                if len(used_by_gpu)!=2 or min(used_by_gpu.values())<=0:
                    method="device_memory_delta"
                    used_by_gpu={i:after_all[i]["used_mib"]-baseline_all[i]["used_mib"] for i in (0,1)}
                assert min(used_by_gpu.values())>0 and sum(used_by_gpu.values())>5500,"SPLIT_GPU_MEMORY_NOT_VERIFIED"
                self.info={"model":self.model.name,"gpu":"0+1","split":self.split,"vram_by_gpu_mib":used_by_gpu,"vram_mib":sum(used_by_gpu.values()),"vram_method":method,"offloaded_layers":off[-1],"load_seconds":round(time.monotonic()-start,2)}
                emit(model_ready=self.info)
                return self
            after=gpu_stats()[self.gpu]
            used=0;method="process"
            if after["uuid"]:
                try:
                    apps=smi("gpu_uuid,pid,used_gpu_memory","compute-apps")
                    used=sum(int(m) for u,p,m in (x.split(",") for x in apps.strip().splitlines()) if u.strip()==after["uuid"] and int(p)==self.proc.pid)
                except (RuntimeError,ValueError,OSError,subprocess.TimeoutExpired):
                    pass
            if used<=5500:
                method="device_memory_delta"
                used=after["used_mib"]-baseline["used_mib"]
            assert used>5500,"GPU_PROCESS_MEMORY_NOT_VERIFIED"
            self.info={"model":self.model.name,"gpu":self.gpu,"vram_mib":used,"vram_method":method,"offloaded_layers":off[-1],"load_seconds":round(time.monotonic()-start,2)}
            emit(model_ready=self.info)
            return self
        except BaseException:
            self.__exit__(*sys.exc_info());raise
    def __exit__(self,*exc):
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=20)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=20)
        if hasattr(self,"handle"):self.handle.close()
        if hasattr(self,"logpath") and self.logpath.exists() and exc[0]:
            raw=self.logpath.read_text(errors="replace")
            emit(engine_failure_categories=[key for key,pat in {"oom":"out of memory|failed to allocate","cuda":"CUDA error|driver version","library":"not found|undefined symbol"}.items() if re.search(pat,raw,re.I)])
        emit(model_stopped=self.model.name,gpu=self.gpu)

def run():
    start=time.monotonic()
    emit(phase="gpu_detection")
    for attempt in range(4):
        try:
            gpu=gpu_stats()
            if len(gpu)==2:break
        except RuntimeError as e:
            if str(e)!="CUDA_GPU_NOT_VISIBLE" or attempt==3:raise
        time.sleep(10)
    emit(gpus=gpu,gpu_backend=GPU_BACKEND)
    assert len(gpu)==2 and all("T4" in g["name"] for g in gpu.values()),"EXPECTED_TWO_T4"
    cache_mode="EXPECTED_CACHE" in globals()
    base=pathlib.Path("/tmp")
    local_cache=cache_mode and globals().get("CACHE_LOAD_MODE","direct")=="local"
    if not cache_mode:
        inputs=list(pathlib.Path("/kaggle/input").rglob("ro-drive-ticket.json"))
        assert len(inputs)==1,"PRIVATE_DRIVE_TICKET_NOT_MOUNTED"
        ticket=json.loads(inputs[0].read_text());token=ticket.pop("access_token")
        assert ticket["run_id"]==EXPECTED_RUN,"TICKET_RUN_MISMATCH"
        assert time.time()<ticket["expires_at"]-600,"DRIVE_TICKET_EXPIRING"
        assert shutil.disk_usage(base).free>sum(x["size"] for x in ticket["assets"])+4*1024**3,"DISK_SPACE_INSUFFICIENT"
    else:
        required=4*1024**3
        if local_cache:
            required+=sum(a["size"] for m in EXPECTED_CACHE for a in m["assets"] if a["kind"]=="model")
        free=shutil.disk_usage(base).free
        emit(local_cache_disk_free_bytes=free,local_cache_disk_required_bytes=required)
        assert free>required,"DISK_SPACE_INSUFFICIENT"
    result={"run_id":EXPECTED_RUN,"gpus":gpu,"copies":[],"models":[],"rows":[]}
    with tempfile.TemporaryDirectory(prefix="ro-kaggle-",dir=base) as temp:
        root=pathlib.Path(temp);engine=root/"engine";engine.mkdir();paths={}
        if cache_mode:
            verify_start=time.monotonic()
            result.update(cache_mode="kaggle_local_disk" if local_cache else "kaggle_read_only",copy_wall_seconds=0,copy_workers=0,cache_local_copy_seconds=0)
            if local_cache:
                emit(cache_local_filesystem=subprocess.run(["df","-T",str(base)],capture_output=True,text=True,check=True).stdout.strip())
            for m in EXPECTED_CACHE:
                name="ro-cache-"+m["group"]+".json"
                found=list(pathlib.Path("/kaggle/input").rglob(name))
                assert len(found)==1,"KAGGLE_CACHE_MANIFEST_NOT_MOUNTED"
                manifest=json.loads(found[0].read_text())
                assert manifest=={k:v for k,v in m.items() if k!="ref"},"KAGGLE_CACHE_MANIFEST_MISMATCH"
                for a in m["assets"]:
                    p=found[0].parent/a["file"]
                    assert p.is_file() and p.stat().st_size==a["size"],"KAGGLE_CACHE_SIZE_MISMATCH"
                    t=time.monotonic()
                    stage_local=local_cache and a["kind"]=="model"
                    if stage_local:
                        dst=root/a["file"]
                        size=0;h=hashlib.sha256();last=t
                        print(f"[내부 복사 시작] {a['name']} | {a['size']/1024**3:.2f} GiB",flush=True)
                        with p.open("rb") as src,dst.open("xb") as out:
                            while data:=src.read(8*1024**2):
                                out.write(data);h.update(data);size+=len(data)
                                now=time.monotonic()
                                if now-last>=30 and size<a["size"]:
                                    copy_progress(a["name"],size,a["size"],now-t);last=now
                        digest=h.hexdigest()
                        assert size==dst.stat().st_size==a["size"],"KAGGLE_LOCAL_SIZE_MISMATCH"
                        assert digest==a["sha256"],"KAGGLE_CACHE_HASH_MISMATCH"
                        p=dst
                    else:
                        print("[캐시 검증 시작] "+a["name"],flush=True)
                        with p.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
                        assert digest==a["sha256"],"KAGGLE_CACHE_HASH_MISMATCH"
                    elapsed=round(time.monotonic()-t,3)
                    if stage_local:
                        result["cache_local_copy_seconds"]+=elapsed
                        copy_progress(a["name"],a["size"],a["size"],elapsed,verified=True)
                    else:
                        print(f"[캐시 검증 완료] {a['name']} | {elapsed:.2f}초",flush=True)
                    result["copies"].append({"name":a["name"],"bytes":a["size"],"seconds":elapsed,"sha256":digest,"source":"kaggle_input_to_local" if stage_local else "kaggle_input"})
                    if a["kind"] in ("llama","cudart"):
                        with tarfile.open(p,"r:*") as tf:tf.extractall(engine,filter="data")
                    elif a["kind"]=="model":
                        with p.open("rb") as f:assert f.read(4)==b"GGUF"
                        paths[a["key"]]=p
            result["cache_verify_seconds"]=round(time.monotonic()-verify_start,3)
            result["cache_local_copy_seconds"]=round(result["cache_local_copy_seconds"],3)
            emit(cache_mode=result["cache_mode"],cache_verify_seconds=result["cache_verify_seconds"],cache_local_copy_seconds=result["cache_local_copy_seconds"],external_copy_seconds=0)
        else:
            # At most three transfers; archives are unpacked serially only after verification.
            assets=ticket["assets"]
            transfer_start=time.monotonic()
            def transfer(a):
                p=root/(a["key"]+"-"+a["name"])
                return copy_drive(a,p,token)
            with ThreadPoolExecutor(max_workers=3) as copier:
                jobs=[copier.submit(transfer,a) for a in assets]
                for f in jobs:
                    result["copies"].append(f.result())
            result["copy_wall_seconds"]=round(time.monotonic()-transfer_start,3)
            result["copy_workers"]=3
            emit(copy_wall_seconds=result["copy_wall_seconds"],copy_workers=3)
            for a in assets:
                p=root/(a["key"]+"-"+a["name"])
                if a["kind"] in ("llama","cudart"):
                    with tarfile.open(p,"r:*") as tf:tf.extractall(engine,filter="data")
                    p.unlink()
                elif a["kind"]=="model":
                    with p.open("rb") as f:assert f.read(4)==b"GGUF"
                    paths[a["key"]]=p
            del token,ticket
        server=next(engine.rglob("llama-server"));server.chmod(server.stat().st_mode|0o100)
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
        result["benchmark_kind"]="synthetic_200_parallel_copy_and_validation"
        result["input_count"]=len(rows)
        spans=[]
        def timed(stage,row,fn,model):
            t=time.monotonic();value=fn(row,model.base)
            spans.append({"stage":stage,"id":row["id"],"start":t-start,"end":time.monotonic()-start})
            emit(stage=stage,id=row["id"],status=value.get("status","VERDICT"),gpu=model.gpu)
            return value
        with ExitStack() as stack:
            index=stack.enter_context(Model(server,engine,paths["index"],0,18080,root))
            correct=stack.enter_context(Model(server,engine,paths["correct"],1,18081,root))
            result["models"] += [index.info,correct.info]
            result["dual_gpu_snapshot"]=gpu_stats();emit(dual_gpu_snapshot=result["dual_gpu_snapshot"])
            with ThreadPoolExecutor(max_workers=1) as translator,ThreadPoolExecutor(max_workers=1) as corrector:
                ts=[translator.submit(timed,"index",row,pipeline.index_task,index) for row in rows];cs=[]
                for row,f in zip(rows,ts):
                    v=f.result();row.update(draft=v["value"],index_status=v["status"])
                    if v["status"]=="COMPLETED" and row["draft"]:
                        cs.append((row,corrector.submit(timed,"correct",row,pipeline.correct_task,correct)))
                    else:
                        row.update(corrected="",correction_status="SKIPPED")
                for row,f in cs:
                    v=f.result();row.update(corrected=v["value"],correction_status=v["status"])
        result["overlap_seconds"]=round(sum(max(0,min(a["end"],b["end"])-max(a["start"],b["start"])) for a in spans if a["stage"]=="index" for b in spans if b["stage"]=="correct"),3)
        assert result["overlap_seconds"]>0,"NO_INFERENCE_OVERLAP"
        emit(overlap_seconds=result["overlap_seconds"])
        with Model(server,engine,paths["verify"],0,18082,root) as verifier:
            result["models"].append(verifier.info)
            for row in rows:
                if row["index_status"]!="COMPLETED" or not row["draft"]:
                    verdict={"original":"SKIPPED","corrected":"SKIPPED"}
                else:
                    verdict=timed("verify",{**row,"candidate":row["corrected"]},pipeline.verify_task,verifier)
                result["rows"].append({**row,"verdict":verdict,"checks":{"original":pipeline.quality_checks(row["source"],row["draft"],row["terms"]),"corrected":pipeline.quality_checks(row["source"],row["corrected"],row["terms"])},"selection":pipeline.choose(row,verdict)})
        result["final_gpu_snapshot"]=gpu_stats()
    result["elapsed_seconds"]=round(time.monotonic()-start,2);result["spans"]=spans
    result["verified"]=sum(r["selection"]["status"]=="MODEL_VERIFIED" for r in result["rows"])
    result["stage_metrics"]={}
    for stage in ("index","correct","verify"):
        ss=[s for s in spans if s["stage"]==stage]
        result["stage_metrics"][stage]={"calls":len(ss),"inference_seconds":round(sum(s["end"]-s["start"] for s in ss),3),"wall_seconds":round(max(s["end"] for s in ss)-min(s["start"] for s in ss),3) if ss else 0}
    parallel=[s for s in spans if s["stage"] in ("index","correct")]
    result["parallel_wall_seconds"]=round(max(s["end"] for s in parallel)-min(s["start"] for s in parallel),3)
    result["parallel_serial_estimate_seconds"]=round(sum(s["end"]-s["start"] for s in parallel),3)
    result["status_counts"]={stage:{status:sum(r[key]==status for r in result["rows"]) for status in ("COMPLETED","ERROR","SKIPPED")} for stage,key in (("index","index_status"),("correct","correction_status"))}
    result["status_counts"]["verify"]={status:sum(status in r["verdict"].values() for r in result["rows"]) for status in ("ACCEPT","REJECT","SKIPPED","ERROR","UNSURE")}
    result["status_counts"]["verify"]["other"]=sum(any(v not in ("ACCEPT","REJECT","SKIPPED") for v in r["verdict"].values()) for r in result["rows"])
    pathlib.Path("/kaggle/working/ro-kaggle-report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    emit(test_complete=True,rows=len(result["rows"]),verified=result["verified"],seconds=result["elapsed_seconds"])
try:run()
except Exception as e:
    # Notebook output must not contain raw HTTP response bodies or credentials.
    code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
    emit(test_failed=code)
    raise RuntimeError(code) from None
