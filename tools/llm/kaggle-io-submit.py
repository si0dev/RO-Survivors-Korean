"""Submit an isolated CPU storage test; never submit another GPU job."""
import os,json,pathlib,tempfile,time,re
from kaggle.api.kaggle_api_extended import KaggleApi
from kaggle_model_cache import cache_ref,verify_inventory,ready
ROOT=pathlib.Path(__file__).resolve().parent
def log(k,v):print(k+"="+str(v),flush=True)
def state(x):return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
def main():
    api=KaggleApi();api.authenticate()
    owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert re.fullmatch(r"[A-Za-z0-9_-]+",owner)
    run_id=os.environ["GITHUB_RUN_ID"]
    # A different private notebook isolates the storage measurement from the
    # existing GPU queue. Do not replace or delete the original notebook.
    slug="ro-survivors-korean-io-benchmark"
    ref=owner+"/"+slug
    gpu_ref=owner+"/ro-survivors-korean/9"
    g=api.kernels_status(gpu_ref)
    log("GPU_VERSION9_STATUS",state(g.status))
    log("GPU_VERSION9_FAILURE_PRESENT",bool(g.failure_message))
    # Only use an actual named session ID from the exact-version response.
    # Version number 9 is NOT assumed to be a session ID.
    try:
        from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelRequest
        req=ApiGetKernelRequest();req.user_name=owner;req.kernel_slug="ro-survivors-korean";req.version_label=api._kernel_version_label("9")
        with api.build_kaggle_client() as client:
            response=client.kernels.kernels_api_client.get_kernel(req)
        for label,obj in (("response",response),("metadata",getattr(response,"metadata",None)),("blob",getattr(response,"blob",None))):
            if obj is not None:
                log("GPU_VERSION9_"+label.upper()+"_FIELDS",json.dumps([k for k in dir(obj) if not k.startswith("_") and not callable(getattr(obj,k,None))]))
    except Exception as e:log("GPU_DETAIL_QUERY_ERROR",type(e).__name__)
    with tempfile.TemporaryDirectory(prefix="ro-io-submit-") as td:
        root=pathlib.Path(td)
        refs=json.loads(os.environ["RO_KAGGLE_IO_REFS"])
        assert set(refs)=={"index","correct","verify"}
        expected=[]
        for group,slug_name in refs.items():
            assert re.fullmatch(r"ro-model-cache-"+group+r"-[a-f0-9]{16}",slug_name)
            cache=owner+"/"+slug_name
            ready(api,cache)
            d=root/group;d.mkdir()
            name="ro-cache-"+group+".json"
            api.dataset_download_file(cache,name,path=str(d),force=True,quiet=True,unzip=True)
            files=list(d.rglob(name));assert len(files)==1
            m=json.loads(files[0].read_text())
            assert cache_ref(owner,m)==cache and m["group"]==group
            verify_inventory(api,cache,m)
            expected.append({"ref":cache,**m})
        # Reuse the same private diagnostic slug only if it is idle.
        existing=api.kernels_list_with_response(mine=True,search="RO Survivors Korean IO Benchmark",page_size=100)
        if any(k and k.ref==ref for k in existing.kernels or []):
            st=state(api.kernels_status(ref).status)
            assert st in ("complete","error","failed","cancelled","canceled","cancel_acknowledged","idle","not_started","notstarted"),"IO_NOTEBOOK_NOT_IDLE"
        notebook=root/"notebook";notebook.mkdir()
        code="EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_MODELS="+repr(expected)+"\n"+(ROOT/"kaggle-io-remote.py").read_text()
        compile(code,"io-benchmark","exec")
        (notebook/"io.ipynb").write_text(json.dumps({"nbformat":4,"nbformat_minor":5,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"}},"cells":[{"cell_type":"code","id":"io-benchmark","metadata":{},"source":code.splitlines(keepends=True),"execution_count":None,"outputs":[]}]}))
        (notebook/"kernel-metadata.json").write_text(json.dumps({"id":ref,"title":"RO Survivors Korean IO Benchmark","code_file":"io.ipynb","language":"python","kernel_type":"notebook","is_private":True,"enable_gpu":False,"enable_tpu":False,"enable_internet":False,"dataset_sources":[m["ref"] for m in expected],"competition_sources":[],"kernel_sources":[],"model_sources":[]}))
        pushed=api.kernels_push(str(notebook),timeout="3600")
        assert pushed and not pushed.error and pushed.versionNumber and not pushed.invalidDatasetSources,"IO_SUBMIT_FAILED"
        version_ref=ref+"/"+str(pushed.versionNumber)
        log("IO_SUBMITTED",version_ref)
        log("IO_PUSH_RESPONSE_FIELDS",json.dumps([k for k in dir(pushed) if not k.startswith("_") and not callable(getattr(pushed,k,None))]))
        queued_at=time.monotonic()
        started=False
        for attempt in range(280):
            try:st=state(api.kernels_status(version_ref).status)
            except Exception as e:
                if attempt>=8 or getattr(getattr(e,"response",None),"status_code",None)!=404:raise
                st="pending_status_registration"
            log("IO_STATUS",st)
            if st=="complete":break
            if st in ("error","failed","cancelled","canceled","cancel_acknowledged","cancel_requested"):
                raise RuntimeError("IO_REMOTE_"+st.upper())
            if st=="running":started=True
            if not started and time.monotonic()-queued_at>=600:
                log("IO_REMOTE_PENDING",version_ref)
                raise RuntimeError("IO_QUEUE_TIMEOUT_REMOTE_RETAINED")
            time.sleep(15)
        else:raise RuntimeError("IO_POLL_TIMEOUT")
        out=root/"output";out.mkdir()
        api.kernels_output(version_ref,str(out),file_pattern=r"(^|/)ro-kaggle-io-report\.json$",force=True,quiet=True)
        report=json.loads((out/"ro-kaggle-io-report.json").read_text())
        assert report["run_id"]==run_id and report["kind"]=="kaggle_cpu_storage_only" and len(report["models"])==3
        log("IO_BENCHMARK_RESULT",json.dumps(report,ensure_ascii=False))
if __name__=="__main__":main()
