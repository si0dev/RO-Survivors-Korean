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
