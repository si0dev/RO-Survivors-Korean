"""Isolated Kaggle test. No production writes."""
import os,sys,time,json,hashlib,subprocess,tempfile,pathlib,tarfile,shutil,re
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import requests

def emit(**kw):
    print(json.dumps(kw,ensure_ascii=False),flush=True)

def gpu_stats():
    raw=subprocess.check_output(["nvidia-smi","--query-gpu=index,name,uuid,memory.total,memory.used","--format=csv,noheader,nounits"],text=True)
    return {int(i):{"name":n.strip(),"uuid":u.strip(),"total_mib":int(t),"used_mib":int(m)} for i,n,u,t,m in (x.split(",") for x in raw.strip().splitlines())}

def copy_drive(asset,dest,token):
    start=time.monotonic();h=hashlib.sha256();size=0;last=0
    with requests.get("https://www.googleapis.com/drive/v3/files/"+asset["id"],params={"alt":"media","supportsAllDrives":"true"},headers={"Authorization":"Bearer "+token},stream=True,timeout=(30,120)) as r:
        if r.status_code!=200: raise RuntimeError("DRIVE_DOWNLOAD_HTTP_"+str(r.status_code))
        with dest.open("wb") as f:
            for data in r.iter_content(8*1024*1024):
                if not data:continue
                f.write(data);h.update(data);size+=len(data)
                if time.monotonic()-last>30:
                    emit(copy=asset["name"],bytes=size,total=asset["size"]);last=time.monotonic()
    assert size==asset["size"] and h.hexdigest()==asset["sha256"],"DRIVE_COPY_HASH_MISMATCH"
    result={"name":asset["name"],"bytes":size,"seconds":round(time.monotonic()-start,2),"sha256":h.hexdigest()}
    emit(drive_verified=result)
    return result

class Model:
    def __init__(self,server,engine,model,gpu,port,root):
        self.gpu=gpu;self.port=port;self.base=f"http://127.0.0.1:{port}"
        self.model=model;self.root=root;self.server=server;self.engine=engine;self.proc=None
    def __enter__(self):
        try:
            env=dict(os.environ,CUDA_VISIBLE_DEVICES=str(self.gpu),LD_LIBRARY_PATH=":".join(sorted({str(p.parent) for p in self.engine.rglob("*.so*")}))+":"+os.environ.get("LD_LIBRARY_PATH",""))
            help_result=subprocess.run([str(self.server),"--help"],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=45)
            if help_result.returncode:raise RuntimeError("ENGINE_HELP_FAILED")
            cmd=[str(self.server),"-m",str(self.model),"-ngl","all","--load-mode","none","-c","8192","-np","2","--host","127.0.0.1","--port",str(self.port)]
            for flag,args in (("--fit",["off"]),("--jinja",[]),("--reasoning",["off"]),("--log-verbosity",["4"])):
                if flag in help_result.stdout:cmd.extend([flag,*args])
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
            gpu_uuid=gpu_stats()[self.gpu]["uuid"]
            apps=subprocess.check_output(["nvidia-smi","--query-compute-apps=gpu_uuid,pid,used_gpu_memory","--format=csv,noheader,nounits"],text=True)
            used=sum(int(m) for u,p,m in (x.split(",") for x in apps.strip().splitlines()) if u.strip()==gpu_uuid and int(p)==self.proc.pid)
            assert used>5500,"GPU_PROCESS_MEMORY_NOT_VERIFIED"
            self.info={"model":self.model.name,"gpu":self.gpu,"vram_mib":used,"offloaded_layers":off[-1],"load_seconds":round(time.monotonic()-start,2)}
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
    gpu=gpu_stats();emit(gpus=gpu)
    assert len(gpu)==2 and all("T4" in g["name"] for g in gpu.values()),"EXPECTED_TWO_T4"
    inputs=list(pathlib.Path("/kaggle/input").rglob("ro-drive-ticket.json"))
    assert len(inputs)==1,"PRIVATE_DRIVE_TICKET_NOT_MOUNTED"
    ticket=json.loads(inputs[0].read_text());token=ticket.pop("access_token")
    assert ticket["run_id"]==EXPECTED_RUN,"TICKET_RUN_MISMATCH"
    assert time.time()<ticket["expires_at"]-600,"DRIVE_TICKET_EXPIRING"
    base=pathlib.Path("/tmp")
    assert shutil.disk_usage(base).free>sum(x["size"] for x in ticket["assets"])+4*1024**3,"DISK_SPACE_INSUFFICIENT"
    result={"run_id":EXPECTED_RUN,"gpus":gpu,"copies":[],"models":[],"rows":[]}
    with tempfile.TemporaryDirectory(prefix="ro-kaggle-",dir=base) as temp:
        root=pathlib.Path(temp);engine=root/"engine";engine.mkdir();paths={}
        for a in ticket["assets"]:
            p=root/(a["key"]+"-"+a["name"])
            result["copies"].append(copy_drive(a,p,token))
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
        rows=[{"id":str(i+1),"source":s,"context":"RO Survivors game UI and skill descriptions","terms":{}} for i,s in enumerate(sources)]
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
                    assert v["status"]=="COMPLETED" and row["draft"],"INDEX_FAILED"
                    cs.append(corrector.submit(timed,"correct",row,pipeline.correct_task,correct))
                for row,f in zip(rows,cs):
                    v=f.result();row.update(corrected=v["value"],correction_status=v["status"])
                    assert v["status"]=="COMPLETED","CORRECTION_FAILED"
        result["overlap_seconds"]=round(sum(max(0,min(a["end"],b["end"])-max(a["start"],b["start"])) for a in spans if a["stage"]=="index" for b in spans if b["stage"]=="correct"),3)
        assert result["overlap_seconds"]>0,"NO_INFERENCE_OVERLAP"
        emit(overlap_seconds=result["overlap_seconds"])
        with Model(server,engine,paths["verify"],0,18082,root) as verifier:
            result["models"].append(verifier.info)
            for row in rows:
                verdict=timed("verify",{**row,"candidate":row["corrected"]},pipeline.verify_task,verifier)
                assert all(v in ("ACCEPT","REJECT") for v in verdict.values()),"VERIFIER_FAILED"
                result["rows"].append({**row,"verdict":verdict,"selection":pipeline.choose(row,verdict)})
        result["final_gpu_snapshot"]=gpu_stats()
    result["elapsed_seconds"]=round(time.monotonic()-start,2);result["spans"]=spans
    result["verified"]=sum(r["selection"]["status"]=="MODEL_VERIFIED" for r in result["rows"])
    pathlib.Path("/kaggle/working/ro-kaggle-report.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))
    emit(test_complete=True,rows=len(result["rows"]),verified=result["verified"],seconds=result["elapsed_seconds"])
try:run()
except Exception as e:
    # Notebook output must not contain raw HTTP response bodies or credentials.
    code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
    emit(test_failed=code)
    raise RuntimeError(code) from None
