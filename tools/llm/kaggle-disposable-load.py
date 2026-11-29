"""Isolated load test: bounded allocation attempts, disposable private notebooks only."""
import os,json,pathlib,tempfile,time,re,sys,signal,importlib
from kaggle.api.kaggle_api_extended import KaggleApi
from kaggle_model_cache import cache_ref,verify_inventory,ready
from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelRequest,ApiDeleteKernelRequest
ROOT=pathlib.Path(__file__).resolve().parent
TERMINAL={"complete","error","failed","cancelled","canceled","cancel_acknowledged"}
IDLE=TERMINAL|{"not_started","notstarted","idle"}
QUEUE={"queued","initializing","pending","starting","submitted","new_script","pending_status_registration"}
def log(k,v):print(k+"="+json.dumps(v,ensure_ascii=False),flush=True)
def state(x):return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
def http(e):return getattr(getattr(e,"response",None),"status_code",None)
def stop(*args):raise InterruptedError("CI_CANCELLED")
signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)

def owned(api):
    items=[];token=None
    for _ in range(10):
        page=api.kernels_list_with_response(mine=True,page_size=100,page_token=token)
        items.extend(x for x in page.kernels or [] if x)
        token=page.next_page_token
        if not token:return items
    raise RuntimeError("ACCOUNT_SCAN_INCOMPLETE")

def active(api):
    return [{"ref":x.ref,"status":s} for x in owned(api) if (s:=state(api.kernels_status(x.ref).status)) not in IDLE]

def quota(api):
    q=api.quota_view().gpu_quota
    assert q is not None,"GPU_QUOTA_UNAVAILABLE"
    return {"used":q.time_used.total_seconds(),"total":q.total_time_allowed.total_seconds(),"reserved":q.time_reserved.total_seconds() if q.time_reserved is not None else None}

def identity(api,ref,run_id,attempt):
    owner,slug=ref.split("/")
    with api.build_kaggle_client() as client:
        req=ApiGetKernelRequest();req.user_name=owner;req.kernel_slug=slug
        try:d=client.kernels.kernels_api_client.get_kernel(req)
        except Exception as e:
            if http(e)==404:return None
            raise
    assert d.metadata.ref==ref and d.metadata.is_private,"DISPOSABLE_NOTEBOOK_IDENTITY_MISMATCH"
    body=d.blob.source
    assert "EXPECTED_RUN="+repr(run_id) in body and "EXPECTED_ATTEMPT="+str(attempt) in body,"DISPOSABLE_NOTEBOOK_SOURCE_MISMATCH"
    return d

def cleanup(api,ref,run_id,attempt,reserved_before):
    # Delete only this CI-created disposable notebook; never the original
    # notebook, its versions, or the four permanent cache datasets.
    assert re.fullmatch(r"[^/]+/ro-load-test-"+re.escape(run_id)+r"-[0-9]+-"+str(attempt),ref)
    d=identity(api,ref,run_id,attempt)
    if d is not None:
        log("DISPOSABLE_BEFORE_DELETE",{"ref":ref,"status":state(api.kernels_status(ref).status)})
        owner,slug=ref.split("/")
        with api.build_kaggle_client() as client:
            req=ApiDeleteKernelRequest();req.user_name=owner;req.kernel_slug=slug
            response=client.kernels.kernels_api_client.delete_kernel(req)
            assert not response.error_message,"DISPOSABLE_DELETE_REJECTED"
        log("DISPOSABLE_DELETE_ACCEPTED",ref)
    else:log("DISPOSABLE_ALREADY_ABSENT",ref)
    # Public API cannot attest to the internal scheduler's process state.
    # Require both notebook absence and no visible active or reserved GPU
    # resources, twice, before permitting another attempt.
    stable=0
    for _ in range(12):
        absent=identity(api,ref,run_id,attempt) is None and not any(x.ref==ref for x in owned(api))
        leftovers=active(api);q=quota(api)
        log("CLEANUP_CHECK",{"ref":ref,"absent":absent,"active":leftovers,"quota":q})
        clear=absent and not leftovers and reserved_before is not None and q["reserved"] is not None and q["reserved"]<=reserved_before
        stable=stable+1 if clear else 0
        if stable>=2:
            log("DISPOSABLE_CLEANUP_VERIFIED_BY_PUBLIC_API",ref);return
        time.sleep(5)
    raise RuntimeError("DISPOSABLE_CLEANUP_UNCONFIRMED")

def manifest(api,owner,root):
    refs=json.loads(os.environ["RO_KAGGLE_CACHE_REFS"])
    assert set(refs)=={"index","correct","verify","engine"}
    expected=[]
    for group,slug in refs.items():
        assert re.fullmatch(r"ro-model-cache-"+group+r"-[a-f0-9]{16}",slug)
        ref=owner+"/"+slug;ready(api,ref)
        name="ro-cache-"+group+".json";d=root/group;d.mkdir()
        api.dataset_download_file(ref,name,path=str(d),force=True,quiet=True,unzip=True)
        found=list(d.rglob(name));assert len(found)==1
        m=json.loads(found[0].read_text())
        assert m["group"]==group and cache_ref(owner,m)==ref
        verify_inventory(api,ref,m);expected.append({"ref":ref,**m})
    assert sum(len(m["assets"]) for m in expected)==8
    return expected

def verify_report(report,expected,run_id,attempt):
    assert report["run_id"]==run_id and report["kind"]=="local_copy_and_gpu_load_only" and report["inference_requests"]==0
    assert len(report["rounds"])==1
    r=report["rounds"][0]
    assert r["workers"]==3 and r["mode"]=="parallel_copy_and_load"
    assets={a["key"]:a for m in expected for a in m["assets"] if a["kind"]=="model"}
    assert len(r["copies"])==len(r["models"])==3 and set(c["key"] for c in r["copies"])==set(assets)
    for c in r["copies"]:
        assert c["bytes"]==assets[c["key"]]["size"] and c["sha256"]==assets[c["key"]]["sha256"]
    assert [m["gpu"] for m in r["models"]]==[0,1,0]
    assert all(m["offloaded_layers"][0]==m["offloaded_layers"][1] and m["vram_mib"]>5500 for m in r["models"])
    p=r["split_probe"];assert p["status"] in ("loaded","failed")
    if p["status"]=="loaded":
        m=p["model"]
        assert m["gpu"]=="0+1" and m["offloaded_layers"][0]==m["offloaded_layers"][1]
        assert set(m["vram_by_gpu_mib"])=={"0","1"} and min(m["vram_by_gpu_mib"].values())>0
    log("SPLIT_PROBE_RESULT",p)
    log("LOAD_BENCHMARK_RESULT",report)

def main():
    api=KaggleApi();api.authenticate()
    owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert owner.casefold()=="clcocd"
    run_id=os.environ["GITHUB_RUN_ID"];run_attempt=os.environ["GITHUB_RUN_ATTEMPT"]
    assert run_id.isdecimal() and run_attempt.isdecimal()
    marker=pathlib.Path(os.environ["RO_KAGGLE_SESSION_MARKER"])
    if "--cleanup" in sys.argv:
        if marker.exists():
            m=json.loads(marker.read_text())
            assert m["run_id"]==run_id and m["ref"]==owner+"/ro-load-test-"+run_id+"-"+run_attempt+"-"+str(m["attempt"])
            cleanup(api,m["ref"],run_id,m["attempt"],m["reserved_before"]);marker.unlink()
        leftovers=active(api);log("ACCOUNT_ACTIVE_AFTER",leftovers)
        assert not leftovers,"ACTIVE_SESSIONS_REMAIN"
        return
    leftovers=active(api);log("ACCOUNT_ACTIVE_BEFORE",leftovers)
    assert not leftovers,"ACTIVE_SESSIONS_REMAIN"
    for v in (11,12):
        st=state(api.kernels_status(owner+"/ro-survivors-korean/"+str(v)).status)
        log("PREVIOUS_VERSION_STATUS",{"version":v,"status":st});assert st in TERMINAL
    q=quota(api);log("GPU_QUOTA",q)
    assert q["total"]-q["used"]>=1200 and q["reserved"]==0,"GPU_QUOTA_OR_RESERVATION_NOT_CLEAR"
    with tempfile.TemporaryDirectory(prefix="ro-disposable-load-") as td:
        root=pathlib.Path(td);expected=manifest(api,owner,root)
        helpers,sep,_=(ROOT/"kaggle-smoke-remote.py").read_text().partition("\ndef run():\n")
        assert sep and "class Model:" in helpers
        for attempt in (1,2,3):
            leftovers=active(api);q=quota(api)
            assert not leftovers and q["reserved"]==0,"PREVIOUS_ATTEMPT_NOT_CLEAR"
            slug=f"ro-load-test-{run_id}-{run_attempt}-{attempt}";ref=owner+"/"+slug
            assert not any(x.ref==ref for x in owned(api)) and identity(api,ref,run_id,attempt) is None,"DISPOSABLE_NAME_ALREADY_EXISTS"
            notebook=root/slug;notebook.mkdir()
            code="EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_ATTEMPT="+str(attempt)+"\nEXPECTED_CACHE="+repr(expected)+"\n"+helpers+"\n"+(ROOT/"kaggle-overlap-load-remote.py").read_text()
            compile(code,"overlap-split","exec")
            nb={"nbformat":4,"nbformat_minor":5,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"}},"cells":[{"cell_type":"code","id":"overlap-split","metadata":{},"source":code.splitlines(keepends=True),"execution_count":None,"outputs":[]}]}
            (notebook/"load.ipynb").write_text(json.dumps(nb))
            (notebook/"kernel-metadata.json").write_text(json.dumps({"id":ref,"title":slug.replace("-"," "),"code_file":"load.ipynb","language":"python","kernel_type":"notebook","is_private":True,"enable_gpu":True,"enable_tpu":False,"enable_internet":False,"machine_shape":"NvidiaTeslaT4","dataset_sources":[m["ref"] for m in expected],"competition_sources":[],"kernel_sources":[],"model_sources":[]}))
            # Record before submission so the always-run step can find the
            # exact notebook even if the push response is interrupted.
            data={"ref":ref,"run_id":run_id,"attempt":attempt,"reserved_before":q["reserved"]}
            tmp=marker.with_suffix(".tmp");tmp.write_text(json.dumps(data));tmp.replace(marker)
            retry=False
            try:
                log("GPU_ATTEMPT",attempt)
                pushed=api.kernels_push(str(notebook),timeout="1200",acc="NvidiaTeslaT4")
                assert pushed and not pushed.error and pushed.versionNumber and not pushed.invalidDatasetSources,"GPU_SUBMIT_FAILED"
                target=ref+"/"+str(pushed.versionNumber);log("GPU_SUBMITTED",target)
                started=time.monotonic();running=None
                while True:
                    try:s=state(api.kernels_status(target).status)
                    except Exception as e:
                        if http(e)!=404 or time.monotonic()-started>60:raise
                        s="pending_status_registration"
                    log("GPU_STATUS",{"attempt":attempt,"status":s,"seconds":round(time.monotonic()-started)})
                    if s=="complete":
                        out=notebook/"output";out.mkdir()
                        api.kernels_output(target,str(out),file_pattern=r"(^|/)ro-kaggle-load-report\.json$",force=True,quiet=True)
                        report=json.loads((out/"ro-kaggle-load-report.json").read_text());verify_report(report,expected,run_id,attempt)
                        return
                    if s in TERMINAL or s=="cancel_requested":raise RuntimeError("REMOTE_"+s.upper())
                    if s=="running" and running is None:running=time.monotonic()
                    if running is None and time.monotonic()-started>=300:
                        assert s in QUEUE,"UNEXPECTED_ALLOCATION_STATUS"
                        log("GPU_ALLOCATION_TIMEOUT",attempt);retry=True;break
                    if running is not None and time.monotonic()-running>=1500:raise RuntimeError("REMOTE_EXECUTION_TIMEOUT")
                    time.sleep(15)
            finally:
                cleanup(api,ref,run_id,attempt,q["reserved"]);marker.unlink()
            if not retry:break
            if attempt<3:time.sleep(15)
        raise RuntimeError("GPU_ALLOCATION_FAILED_AFTER_THREE_ATTEMPTS")
if __name__=="__main__":main()
