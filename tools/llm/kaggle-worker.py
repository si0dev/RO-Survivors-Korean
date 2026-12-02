"""Production Kaggle allocation and session-only cleanup."""
import importlib,json,os,pathlib,tempfile,time,re,signal,sys
from urllib.parse import urlsplit,parse_qsl,urlunsplit,urlencode
from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelRequest,ApiCreateKernelSessionRequest,ApiCancelKernelSessionRequest
from kagglesdk.common.types.operations_service import GetOperationRequest
from kaggle_cache import cache_ref,verify_inventory,ready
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

def outcome(value):
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("availability="+value+"\n")
def pending():
    rows=json.loads((pathlib.Path(os.environ["RO_KAGGLE_LLM_DIR"])/"pending.json").read_text())
    # The authenticated plan already enforces the configured per-run limit.
    assert isinstance(rows,list) and 0<len(rows)<=999999,"INVALID_PRODUCTION_BATCH"
    assert len({r["id"] for r in rows})==len(rows)
    for r in rows:
        assert set(r)=={"id","source","context","terms"} and re.fullmatch(r"[0-9]{1,6}",r["id"])
        assert isinstance(r["source"],str) and 0<len(r["source"])<=1200 and not re.search(r"[\r\n]",r["source"])
        assert isinstance(r["context"],str) and isinstance(r["terms"],dict)
    return rows
def verify_production(report,expected,rows,run_id):
    import pipeline
    assert report["kind"]=="production_translation" and report["run_id"]==run_id
    n=len(report["rows"])
    assert report["input_count"]==len(rows) and 0<n<=len(rows)
    assert type(report["complete"]) is bool and report["complete"]==(n==len(rows))
    assert [r["id"] for r in report["rows"]]==[r["id"] for r in rows[:n]]
    assets={a["key"]:a for m in expected for a in m["assets"] if a["kind"]=="model"}
    assert len(report["copies"])==3 and set(c["key"] for c in report["copies"])==set(assets)
    for c in report["copies"]:assert c["bytes"]==assets[c["key"]]["size"] and c["sha256"]==assets[c["key"]]["sha256"]
    assert [m["gpu"] for m in report["models"]]==[0,1,"0+1"]
    assert all(m["offloaded_layers"][0]==m["offloaded_layers"][1] and int(m["offloaded_layers"][0])>0 for m in report["models"])
    assert report["models"][2]["split"]=="60,40" and min(report["models"][2]["vram_by_gpu_mib"].values())>0
    selected=[]
    for row,raw in zip(rows,report["rows"]):
        assert all(raw[k]==v for k,v in row.items()),"INPUT_ROW_MISMATCH"
        assert raw["index_status"] in ("COMPLETED","ERROR") and raw["correction_status"] in ("COMPLETED","ERROR","SKIPPED")
        assert all(isinstance(raw[k],str) for k in ("draft","corrected"))
        verdict=raw["verdict"]
        assert set(verdict)=={"original","corrected"} and all(v in ("ACCEPT","REJECT","ERROR","INVALID","SKIPPED") for v in verdict.values())
        choice=pipeline.choose(raw,verdict)
        assert choice==raw["selection"],"SELECTION_MISMATCH"
        selected.append(choice)
    assert report["verified"]==sum(r["status"]=="MODEL_VERIFIED" for r in selected)
    # The same production policy as Colab: unresolved rows are not imported.
    output=pathlib.Path(os.environ["RO_KAGGLE_LLM_DIR"])/"verified.json"
    # Only independently validated results may become visible to the CI artifact step.
    if not report["complete"] and not report["verified"]:return
    tmp=output.with_suffix(".tmp")
    tmp.write_text(json.dumps([r for r in selected if r['status']!='MODEL_INCOMPLETE'],ensure_ascii=False),encoding="utf-8");tmp.chmod(0o600);tmp.replace(output)
    original=sum(pipeline.choose(raw,{**raw["verdict"],"corrected":"REJECT"})["status"]=="MODEL_VERIFIED" for raw in report["rows"])
    counts={"original":original,"recovered":report["verified"]-original,"verified":report["verified"],"total":len(rows)}
    (output.parent/"notification-counts.json").write_text(json.dumps(counts),encoding="utf-8")
    log("KAGGLE_PRODUCTION_RESULT",{k:report[k] for k in ("input_count","verified","complete","elapsed_seconds","stage_metrics","status_counts","stage_overlap_seconds") if k in report})
class RecoverableInterruption(RuntimeError):pass

def smoke_interrupt():
    enabled=os.environ.get('RO_KAGGLE_SMOKE_INTERRUPT')=='1'
    if enabled:
        assert os.environ.get('GITHUB_EVENT_NAME')=='pull_request' and os.environ.get('GITHUB_REF','').startswith('refs/pull/'), 'SMOKE_RESTRICTED_TO_PR'
    return enabled

def execute(response,code,expected,rows,run_id):
    from jupyter_kernel_client import KernelClient
    from websocket import WebSocketConnectionClosedException,WebSocketTimeoutException
    output_path=pathlib.Path(os.environ["RO_KAGGLE_LLM_DIR"])/"verified.json"
    def invalidate():
        output_path.unlink(missing_ok=True)
        (output_path.parent/"notification-counts.json").unlink(missing_ok=True)
    invalidate()
    base,token=endpoint(response)
    k=KernelClient(server_url=base,token=token)
    try:
        k.start(name="python3");log("JUPYTER_CONNECTED",True)
        deadline=time.monotonic()+3600
        previous=[]
        checkpoint="print('RO_CHECKPOINT='+json.dumps(next(RO_CHECKPOINTS),ensure_ascii=False),flush=True)"
        command=code+"\nRO_CHECKPOINTS=run_translation_benchmark()\n"+checkpoint
        for _ in range(len(rows)):
            try:
                remaining=int(deadline-time.monotonic())
                if remaining<=0:raise TimeoutError("KAGGLE_DEADLINE")
                if smoke_interrupt() and previous:
                    log("SYNTHETIC_CHECKPOINT_INTERRUPTION",True)
                    raise ConnectionError("synthetic checkpoint interruption")
                result=k.execute(command,timeout=remaining,stop_on_error=True)
            except (ConnectionError,TimeoutError,WebSocketConnectionClosedException,WebSocketTimeoutException):
                if output_path.exists():
                    log("KAGGLE_PARTIAL_VERIFICATION",len(previous));return
                # No verified checkpoint, but a specific transport failure is retryable.
                raise RecoverableInterruption("KAGGLE_TRANSPORT_INTERRUPTED") from None
            output="".join("".join(o.get("text",[])) for o in result.get("outputs",[]) if o.get("output_type")=="stream" and o.get("name")=="stdout")
            reports=[line[len("RO_CHECKPOINT="):] for line in output.splitlines() if line.startswith("RO_CHECKPOINT=")]
            if result.get("status")!="ok" or not reports or any(o.get("output_type")=="error" for o in result.get("outputs",[])):
                invalidate()
                raise RuntimeError("REMOTE_REPORT_UNAVAILABLE")
            try:
                assert len(reports)==1,"AMBIGUOUS_CHECKPOINT"
                report=json.loads(reports[0])
                current=report["rows"]
                assert len(current)>len(previous) and current[:len(previous)]==previous,"CHECKPOINT_CONFLICT"
                verify_production(report,expected,rows,run_id)
            except (AssertionError,ValueError,KeyError,TypeError,IndexError):
                invalidate()
                raise
            previous=current
            if report["complete"]:return
            command=checkpoint
        raise RuntimeError("CHECKPOINT_LIMIT")
    except Exception:
        # A recognized transport interruption returns above after validating
        # a checkpoint. Other exceptions must not leave an importable result.
        invalidate()
        raise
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
        if quota(api)["remaining"]<1800:
            log("KAGGLE_FALLBACK","insufficient GPU time");outcome("retry");return
        rows=pending()
        smoke=smoke_interrupt()
        if smoke:
            assert len(rows)==2 and [r["source"] for r in rows]==["Deals 120% ATK damage.","Restores 10 HP."],"SMOKE_INPUT_MISMATCH"
        req=ApiGetKernelRequest();req.user_name=owner;req.kernel_slug="ro-survivors-korean"
        d=client.kernels.kernels_api_client.get_kernel(req)
        assert d.metadata.ref==ref and d.metadata.is_private and d.metadata.enable_gpu and not d.metadata.enable_tpu,"PRIVATE_GPU_NOTEBOOK_NOT_CONFIRMED"
        expected=manifests(api,owner)
        assert set(d.metadata.dataset_data_sources or [])=={m["ref"] for m in expected},"NOTEBOOK_CACHE_INPUTS_CHANGED"
        # Cache profiles must stay consistent with the tested assets.
        profiles=json.loads((ROOT/"colab-profiles.json").read_text())
        assert [p["profile"]["filename"] for p in profiles]==[next(a["name"] for m in expected for a in m["assets"] if a["key"]==key) for key in ("index","correct","verify")]
        assert all(p["profile"]["engine"]=="b12343" for p in profiles),"CACHE_ENGINE_CHANGED"
        modules={name:(ROOT/name).read_text() for name in ("pipeline.py","colab-translate.py","colab-review.py","approved-terms.json")}
        bootstrap="import pathlib,sys,tempfile\np=pathlib.Path(tempfile.mkdtemp(prefix='ro-production-code-'))\n"
        bootstrap+="for name,source in "+repr(modules)+".items():\n    (p/name).write_text(source)\nsys.path.insert(0,str(p))\n"
        code=bootstrap+"EXPECTED_CHECKPOINT_INTERVAL="+str(1 if smoke else 20)+"\nEXPECTED_RUN="+repr(run_id)+"\nEXPECTED_CACHE="+repr(expected)+"\nEXPECTED_ROWS="+repr(rows)+"\n"+(ROOT/"kaggle-model.py").read_text()+"\n"+(ROOT/"kaggle-translate-remote.py").read_text()
        compile(code,"production-kaggle","exec")
        for attempt in (1,2,3):
            assert clear(api),"ACCOUNT_NOT_IDLE"
            if quota(api)["remaining"]<1800:
                outcome("retry");return
            m={"ref":ref,"run_id":run_id,"attempt":attempt};save(marker,m)
            allocated=False
            try:
                req=ApiCreateKernelSessionRequest();req.slug=ref;req.language=d.metadata.language;req.kernel_type=d.metadata.kernel_type;req.machine_shape="NvidiaTeslaT4";req.enable_internet=False
                log("GPU_ALLOCATION_ATTEMPT",attempt)
                t=time.monotonic();op=client.kernels.kernels_api_client.create_kernel_session(req)
                m["operation"]=op.name;m["sid"]=ids(op);save(marker,m)
                assert m["sid"],"INITIAL_SESSION_ID_UNAVAILABLE"
                log("GPU_SESSION_ID_CAPTURED",True)
                while True:
                    assert ids(op) in (None,m["sid"]),"SESSION_ID_CHANGED"
                    log("GPU_ALLOCATION_STATUS",{"attempt":attempt,"elapsed":round(time.monotonic()-t),"done":op.done,"error_code":getattr(op.error,"code",None)})
                    if op.error:raise RuntimeError("GPU_SESSION_OPERATION_FAILED")
                    if op.done:
                        execute(op.response,code,expected,rows,run_id);allocated=True;break
                    if time.monotonic()-t>=300:
                        log("GPU_ALLOCATION_TIMEOUT",attempt);break
                    assert op.name,"OPERATION_NAME_MISSING"
                    time.sleep(10);op=get(client,op.name)
            finally:
                # Allocation retries require confirmed cleanup. Successful translation is
                # sealed by CI first, then its exact session is reconciled independently.
                if not allocated:cleanup(api,client,marker,run_id)
            if allocated:
                outcome("allocated");return
            if attempt<3:time.sleep(15)
        assert clear(api),"ACCOUNT_NOT_IDLE"
        log("KAGGLE_FALLBACK","allocation timeout after three confirmed cleanups");outcome("retry")
if __name__=="__main__":
    try:main()
    except RecoverableInterruption:
        # main() already reconciles its exact session in the finally block.
        outcome("retry")
    except Exception as e:
        log("KAGGLE_WORKER_FAILED",str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__)
        raise SystemExit(1) from None
