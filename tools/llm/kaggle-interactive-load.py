"""Interactive Kaggle T4 x2 loading test with session-only cleanup."""
import importlib,json,os,pathlib,tempfile,time,re,signal,sys
from urllib.parse import urlsplit,parse_qsl,urlunsplit,urlencode
from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelRequest,ApiCreateKernelSessionRequest,ApiCancelKernelSessionRequest
from kagglesdk.common.types.operations_service import GetOperationRequest
from kaggle_model_cache import cache_ref,verify_inventory,ready
ext=importlib.import_module("kaggle.api.kaggle_api_extended")
ROOT=pathlib.Path(__file__).resolve().parent
IDLE={"complete","error","failed","cancelled","canceled","cancel_acknowledged","idle","not_started","notstarted"}
def log(k,v):print(k+"="+json.dumps(v,ensure_ascii=False),flush=True)
def state(x):return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
def stop(*args):raise InterruptedError("CI_CANCELLED")
signal.signal(signal.SIGINT,stop);signal.signal(signal.SIGTERM,stop)
def scan(api):
    token=None;active=[]
    for _ in range(10):
        p=api.kernels_list_with_response(mine=True,page_size=100,page_token=token)
        for k in p.kernels or []:
            if k:
                st=state(api.kernels_status(k.ref).status)
                if st not in IDLE:active.append({"ref":k.ref,"status":st})
        token=p.next_page_token
        if not token:return active
    raise RuntimeError("ACCOUNT_SCAN_INCOMPLETE")
def quota(api):
    q=api.quota_view().gpu_quota
    assert q and q.time_reserved is not None,"GPU_QUOTA_UNAVAILABLE"
    return {"reserved":q.time_reserved.total_seconds(),"remaining":(q.total_time_allowed-q.time_used).total_seconds()}
def clear(api):
    a=scan(api);q=quota(api);log("ACCOUNT_ACTIVE",a);log("GPU_QUOTA",q)
    return not a and q["reserved"]==0
def save(marker,m):
    p=marker.with_suffix(".tmp");p.write_text(json.dumps(m));p.chmod(0o600);p.replace(marker)
def ids(op):
    result=set()
    def walk(v):
        if isinstance(v,dict):
            for k,x in v.items():
                if str(k).replace("_","").lower()=="kernelsessionid" and str(x).isdigit() and int(x)>0:result.add(int(x))
                walk(x)
        elif isinstance(v,list):
            for x in v:walk(x)
    walk(op.metadata);walk(op.response)
    assert len(result)<=1,"AMBIGUOUS_SESSION_ID"
    return next(iter(result),None)
def get(client,name):
    req=GetOperationRequest();req.name=name
    return client.common.operations_client.get_operation(req)
def cleanup(api,client,marker,run_id):
    if not marker.exists():return
    m=json.loads(marker.read_text())
    assert m["run_id"]==run_id and m["ref"]==api.get_config_value(api.CONFIG_NAME_USER)+"/ro-survivors-korean","MARKER_MISMATCH"
    sid=m.get("sid")
    if not sid and m.get("operation"):
        for _ in range(6):
            op=get(client,m["operation"]);sid=ids(op)
            if sid:break
            if op.done:break
            time.sleep(5)
    assert sid,"SESSION_ID_UNAVAILABLE_NO_RETRY"
    if not m.get("cancel_accepted"):
        req=ApiCancelKernelSessionRequest();req.kernel_session_id=sid
        r=client.kernels.kernels_api_client.cancel_kernel_session(req)
        assert not r.error_message,"SESSION_CANCEL_REJECTED"
        m["sid"]=sid;m["cancel_accepted"]=True;save(marker,m)
        log("SESSION_ONLY_CANCEL_ACCEPTED",True)
    stable=0
    for _ in range(12):
        stable=stable+1 if clear(api) else 0
        if stable>=2:
            log("SESSION_CLEANUP_CONFIRMED_BY_PUBLIC_API",True);marker.unlink();return
        time.sleep(5)
    raise RuntimeError("SESSION_CLEANUP_UNCONFIRMED")
def manifests(api,owner):
    refs=json.loads(os.environ["RO_KAGGLE_CACHE_REFS"])
    assert set(refs)=={"index","correct","verify","engine"}
    result=[]
    with tempfile.TemporaryDirectory() as tmp:
        for group,slug in refs.items():
            assert re.fullmatch(r"ro-model-cache-"+group+r"-[a-f0-9]{16}",slug)
            ref=owner+"/"+slug;ready(api,ref)
            d=pathlib.Path(tmp)/group;d.mkdir();name="ro-cache-"+group+".json"
            api.dataset_download_file(ref,name,path=str(d),force=True,quiet=True,unzip=True)
            found=list(d.rglob(name));assert len(found)==1
            m=json.loads(found[0].read_text());assert m["group"]==group and cache_ref(owner,m)==ref
            verify_inventory(api,ref,m);result.append({"ref":ref,**m})
    assert sum(len(m["assets"]) for m in result)==8
    return result
def endpoint(response):
    assert isinstance(response,dict),"SESSION_RESPONSE_INVALID"
    plain=response.get("jupyterUrl") or response.get("jupyter_url")
    tokenized=response.get("tokenizedJupyterUrl") or response.get("tokenized_jupyter_url")
    assert isinstance(plain or tokenized,str),"JUPYTER_URL_UNAVAILABLE"
    parts=urlsplit(plain or tokenized)
    assert parts.scheme=="https" and parts.hostname and not parts.username and not parts.password,"UNSAFE_JUPYTER_URL"
    # Do not output either URL or token. They are capability credentials.
    tokens=dict(parse_qsl(urlsplit(tokenized or "").query))
    params=dict(parse_qsl(parts.query))
    token=params.pop("token",None) or tokens.get("token")
    params.pop("token",None)
    path=re.sub(r"/(?:lab|tree|notebooks|api)(?:/.*)?$","",parts.path).rstrip("/")
    return urlunsplit((parts.scheme,parts.netloc,path,urlencode(params),"")),token
def verify(report,expected,run_id):
    assert report["kind"]=="local_copy_and_gpu_load_only" and report["run_id"]==run_id and report["inference_requests"]==0
    assert len(report["rounds"])==1
    r=report["rounds"][0];assert r["mode"]=="parallel_copy_and_load" and r["workers"]==3
    assets={a["key"]:a for m in expected for a in m["assets"] if a["kind"]=="model"}
    assert len(r["copies"])==len(r["models"])==3 and set(c["key"] for c in r["copies"])==set(assets)
    for c in r["copies"]:assert c["bytes"]==assets[c["key"]]["size"] and c["sha256"]==assets[c["key"]]["sha256"]
    assert [m["gpu"] for m in r["models"]]==[0,1,0]
    assert all(m["offloaded_layers"][0]==m["offloaded_layers"][1] and m["vram_mib"]>5500 for m in r["models"])
    p=r["split_probe"];assert p["status"] in ("loaded","failed")
    if p["status"]=="loaded":
        m=p["model"];assert m["gpu"]=="0+1" and m["offloaded_layers"][0]==m["offloaded_layers"][1] and set(m["vram_by_gpu_mib"])=={"0","1"} and min(m["vram_by_gpu_mib"].values())>0
    log("SPLIT_PROBE_RESULT",p);log("LOAD_BENCHMARK_RESULT",report)
def verify_translation(report,expected,run_id):
    assert report["kind"]=="triple_resident_synthetic_200" and report["run_id"]==run_id
    assert report["input_count"]==len(report["rows"])==200 and len({r["source"] for r in report["rows"]})==200
    assert [r["id"] for r in report["rows"]]==[str(i) for i in range(1,201)]
    assets={a["key"]:a for m in expected for a in m["assets"] if a["kind"]=="model"}
    assert len(report["copies"])==3 and set(c["key"] for c in report["copies"])==set(assets)
    for c in report["copies"]:assert c["bytes"]==assets[c["key"]]["size"] and c["sha256"]==assets[c["key"]]["sha256"]
    assert [m["gpu"] for m in report["models"]]==[0,1,"0+1"]
    assert all(m["offloaded_layers"][0]==m["offloaded_layers"][1] for m in report["models"])
    assert report["models"][2]["split"]=="60,40" and min(report["models"][2]["vram_by_gpu_mib"].values())>0
    assert report["verified"]==sum(r["selection"]["status"]=="MODEL_VERIFIED" for r in report["rows"])
    for r in report["rows"]:log("TRANSLATION_RESULT",r)
    log("TRIPLE_TRANSLATION_RESULT",{k:v for k,v in report.items() if k not in ("rows","spans")})
    assert report["stage_metrics"]["index"]["calls"]==200 and report["stage_metrics"]["correct"]["calls"]==200 and report["stage_metrics"]["verify"]["calls"]==200,"INCOMPLETE_STAGE_EXECUTION"
    assert report["stage_overlap_seconds"]["3"]>0,"NO_TRIPLE_INFERENCE_OVERLAP"
def execute(response,code,expected,run_id):
    from jupyter_kernel_client import KernelClient
    base,token=endpoint(response)
    # Fresh session; start a kernel, not a saved notebook run.
    k=KernelClient(server_url=base,token=token)
    try:
        k.start(name="python3")
        log("JUPYTER_CONNECTED",True)
        translate=os.environ.get("RO_KAGGLE_BENCHMARK")=="triple_translation"
        report_path="/kaggle/working/ro-kaggle-triple-report.json" if translate else "/kaggle/working/ro-kaggle-load-report.json"
        result=k.execute(code+"\nprint('RO_REPORT='+pathlib.Path("+repr(report_path)+").read_text().replace(chr(10),''))",timeout=1500,stop_on_error=True)
        output="".join("".join(o.get("text",[])) for o in result.get("outputs",[]) if o.get("output_type")=="stream" and o.get("name")=="stdout")
        for line in output.splitlines():
            if line.startswith("RO_REPORT="):
                report=json.loads(line[len("RO_REPORT="):]);(verify_translation if translate else verify)(report,expected,run_id);return
            if line.startswith("{"):
                try:d=json.loads(line)
                except ValueError:continue
                if "test_failed" in d:log("REMOTE_TEST_FAILED",d["test_failed"])
                if "load_benchmark_round" in d:log("LOAD_BENCHMARK_ROUND",d["load_benchmark_round"])
        raise RuntimeError("REMOTE_REPORT_UNAVAILABLE")
    finally:
        try:k.stop(shutdown_kernel=True)
        except Exception:pass
def main():
    api=ext.KaggleApi();api.authenticate();owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert owner.casefold()=="clcocd"
    run_id=os.environ["GITHUB_RUN_ID"];marker=pathlib.Path(os.environ["RO_KAGGLE_SESSION_MARKER"])
    ref=owner+"/ro-survivors-korean"
    with api.build_kaggle_client() as client:
        if "--cleanup" in sys.argv:
            cleanup(api,client,marker,run_id);assert clear(api),"ACTIVE_SESSIONS_REMAIN";return
        assert not marker.exists() and clear(api),"ACCOUNT_NOT_IDLE"
        assert quota(api)["remaining"]>=1800,"GPU_QUOTA_INSUFFICIENT"
        for v in (11,12):assert state(api.kernels_status(ref+"/"+str(v)).status) in IDLE
        req=ApiGetKernelRequest();req.user_name=owner;req.kernel_slug="ro-survivors-korean"
        d=client.kernels.kernels_api_client.get_kernel(req)
        assert d.metadata.ref==ref and d.metadata.is_private and d.metadata.enable_gpu and not d.metadata.enable_tpu,"PRIVATE_GPU_NOTEBOOK_NOT_CONFIRMED"
        expected=manifests(api,owner)
        assert set(d.metadata.dataset_data_sources or [])=={m["ref"] for m in expected},"NOTEBOOK_CACHE_INPUTS_CHANGED"
        helpers,sep,_=(ROOT/"kaggle-smoke-remote.py").read_text().partition("\ndef run():\n");assert sep
        code="EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_CACHE="+repr(expected)+"\n"+helpers+"\n"+(ROOT/"kaggle-overlap-load-remote.py").read_text()
        if os.environ.get("RO_KAGGLE_BENCHMARK")=="triple_translation":
            modules={name:(ROOT/name).read_text() for name in ("pipeline.py","colab-translate.py","colab-review.py")}
            bootstrap="import pathlib,sys,tempfile\np=pathlib.Path(tempfile.mkdtemp(prefix='ro-triple-code-'))\n"
            bootstrap+="for name,source in "+repr(modules)+".items():\n    (p/name).write_text(source)\nsys.path.insert(0,str(p))\n"
            code=bootstrap+"EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_CACHE="+repr(expected)+"\n"+helpers+"\n"+(ROOT/"kaggle-triple-translate-remote.py").read_text()
        compile(code,"interactive-load-test","exec")
        for attempt in (1,2,3):
            assert clear(api),"ACCOUNT_NOT_IDLE"
            m={"ref":ref,"run_id":run_id,"attempt":attempt};save(marker,m)
            retry=False
            try:
                req=ApiCreateKernelSessionRequest();req.slug=ref;req.language=d.metadata.language;req.kernel_type=d.metadata.kernel_type;req.machine_shape="NvidiaTeslaT4";req.enable_internet=False
                # Do not reuse a potentially CPU-pinned image.
                log("GPU_ALLOCATION_ATTEMPT",attempt)
                t=time.monotonic();op=client.kernels.kernels_api_client.create_kernel_session(req)
                m["operation"]=op.name;m["sid"]=ids(op);save(marker,m)
                assert m["sid"],"INITIAL_SESSION_ID_UNAVAILABLE"
                log("GPU_SESSION_ID_CAPTURED",True)
                while True:
                    new=ids(op)
                    assert new in (None,m["sid"]),"SESSION_ID_CHANGED"
                    log("GPU_ALLOCATION_STATUS",{"attempt":attempt,"elapsed":round(time.monotonic()-t),"done":op.done,"error_code":getattr(op.error,"code",None),"response_fields":sorted(op.response) if isinstance(op.response,dict) else []})
                    if op.error:raise RuntimeError("GPU_SESSION_OPERATION_FAILED")
                    if op.done:
                        execute(op.response,code,expected,run_id);return
                    if time.monotonic()-t>=300:
                        log("GPU_ALLOCATION_TIMEOUT",attempt);retry=True;break
                    assert op.name,"OPERATION_NAME_MISSING"
                    time.sleep(10);op=get(client,op.name)
            finally:
                cleanup(api,client,marker,run_id)
            if not retry:break
            if attempt<3:time.sleep(15)
        raise RuntimeError("GPU_ALLOCATION_FAILED_AFTER_THREE_ATTEMPTS")
if __name__=="__main__":
    try:main()
    except Exception as e:
        # Never expose capability URLs or credentials in tracebacks.
        log("INTERACTIVE_TEST_FAILED",str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__)
        raise SystemExit(1) from None
