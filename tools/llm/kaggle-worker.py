"""Production Kaggle allocation and session-only cleanup."""
import importlib,json,os,pathlib,tempfile,time,re,signal,sys,subprocess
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
    assert isinstance(rows,list) and 0<len(rows)<=200,"INVALID_PRODUCTION_BATCH"
    assert len({r["id"] for r in rows})==len(rows)
    for r in rows:
        assert set(r)=={"id","source","context","terms"} and re.fullmatch(r"[0-9]{1,6}",r["id"])
        assert isinstance(r["source"],str) and 0<len(r["source"])<=1200 and not re.search(r"[\r\n]",r["source"])
        assert isinstance(r["context"],str) and isinstance(r["terms"],dict)
    hints=json.loads((pathlib.Path(os.environ["RO_KAGGLE_LLM_DIR"])/"kaggle-hints.json").read_text())
    assert set(hints)=={r["id"] for r in rows},"KAGGLE_HINT_IDS"
    for r in rows:
        h=hints[r["id"]]
        assert set(h)=={"terms","examples"} and isinstance(h["terms"],dict) and isinstance(h["examples"],list) and len(h["examples"])<=5
        r.update(h)
    return rows
def verify_wave(report,expected,rows,run_id,wave,previous):
    import pipeline
    assert report["kind"]=="supervised_wave" and report["run_id"]==run_id and report["round"]==wave
    assert report["input_count"]==len(rows)==len(report["selected"])
    assert [r["id"] for r in report["selected"]]==[r["id"] for r in rows]
    assert len(report["gpus"])==2 and all("T4" in g["name"] for g in report["gpus"].values())
    assets={a["key"]:a for m in expected for a in m["assets"] if a["kind"]=="model"}
    assert len(report["copies"])==3 and set(c["key"] for c in report["copies"])==set(assets)
    for c in report["copies"]:assert c["bytes"]==assets[c["key"]]["size"] and c["sha256"]==assets[c["key"]]["sha256"]
    assert [m["gpu"] for m in report["models"]]==[0,1,"0+1"]
    assert all(m["offloaded_layers"][0]==m["offloaded_layers"][1] and int(m["offloaded_layers"][0])>0 for m in report["models"])
    assert report["models"][2]["split"]=="60,40" and min(report["models"][2]["vram_by_gpu_mib"].values())>0
    approved={}
    for row,result in zip(rows,report["selected"]):
        assert set(result)=={"id","ko","status"} and isinstance(result["ko"],str)
        if result["status"]=="MODEL_VERIFIED":
            assert all(pipeline.quality_checks(row["source"],result["ko"],row["terms"]).values()),"SUPERVISOR_INTEGRITY_FAILED"
            approved[row["id"]]=result
        else:assert result["status"]=="REVIEW_REQUIRED" and result["ko"]==""
    assert all(approved.get(i)==r for i,r in previous.items()),"PREVIOUS_APPROVAL_CHANGED"
    new=[r for i,r in approved.items() if i not in previous]
    assert report["new"]==new,"WAVE_DELTA_MISMATCH"
    assert isinstance(report["retry"],int) and 0<=report["retry"]<=len(rows)-len(approved)
    assert wave<3 or report["retry"]==0
    return approved
def write_result(selected):
    output=pathlib.Path(os.environ["RO_KAGGLE_LLM_DIR"])/"verified.json"
    tmp=output.with_suffix(".tmp")
    tmp.write_text(json.dumps(selected,ensure_ascii=False),encoding="utf-8");tmp.chmod(0o600);tmp.replace(output)
def publish_wave(wave):
    # Only the CI-side runner receives write credentials; the models cannot invoke this.
    if os.environ.get("RO_KAGGLE_SMOKE")=="1":
        # The synthetic smoke cannot publish or transfer synthetic records.
        data=pathlib.Path(os.environ["RO_KAGGLE_LLM_DIR"])/"verified.json"
        selected=json.loads(data.read_text())
        approved={r["id"]:r for r in selected if r["status"]=="MODEL_VERIFIED"}
        state=pathlib.Path(os.environ["RUNNER_TEMP"])/"kaggle-smoke-handoff.json"
        previous=json.loads(state.read_text()) if state.exists() else {}
        assert all(approved.get(i)==r for i,r in previous.items())
        state.write_text(json.dumps(approved,ensure_ascii=False));state.chmod(0o600)
        log("KAGGLE_SMOKE_HANDOFF",{"round":wave,"count":len(approved)})
        return
    env={k:v for k,v in os.environ.items() if k!="KAGGLE_API_TOKEN"}
    subprocess.run(["bash",str(ROOT/"kaggle-publish.sh"),str(wave)],env=env,check=True)
def execute(response,code,expected,rows,run_id):
    from jupyter_kernel_client import KernelClient
    import supervisor
    base,token=endpoint(response)
    k=KernelClient(server_url=base,token=token)
    def run(code,timeout):
        result=k.execute(code,timeout=timeout,stop_on_error=True)
        if any(o.get("output_type")=="error" for o in result.get("outputs",[])):raise RuntimeError("REMOTE_EXECUTION_FAILED")
        output="".join("".join(o.get("text",[])) for o in result.get("outputs",[]) if o.get("output_type")=="stream" and o.get("name")=="stdout")
        return output
    try:
        k.start(name="python3");log("JUPYTER_CONNECTED",True)
        run("get_ipython().history_manager.enabled = False",30)
        started=time.monotonic()
        run(code,120)
        approved={}
        smoke=os.environ.get("RO_KAGGLE_SMOKE")=="1"
        first_approved=set()
        delivered=[]
        repair_calls=set()
        injected=set()
        log("KAGGLE_TRANSLATION_TARGETS",len(rows))
        for wave in range(4):
            output=run("import json\nprint('RO_WAVE='+json.dumps(next(RO_ROUNDS),ensure_ascii=False))",3600)
            lines=[line[len("RO_WAVE="):] for line in output.splitlines() if line.startswith("RO_WAVE=")]
            assert len(lines)==1,"REMOTE_WAVE_UNAVAILABLE"
            report=json.loads(lines[0])
            # Only fixed reason/action enums and validated item IDs may reach public logs.
            for line in output.splitlines():
                if not line.startswith("{"):continue
                try:item=json.loads(line)
                except ValueError:continue
                if smoke and item.get("smoke_injected") in ("22","23","24","25") and item.get("model") in ("index","correct","verify") and type(item.get("call")) is int:
                    injected.add((item["smoke_injected"],item["model"]))
                    log("KAGGLE_SMOKE_INJECTED",{key:item[key] for key in ("smoke_injected","model","call")})
                if smoke and item.get("smoke_repair") in ("22","23","25") and item.get("model") in ("index","correct") and type(item.get("call")) is int:
                    repair_calls.add((item["smoke_repair"],item["model"]))
                    log("KAGGLE_SMOKE_REPAIR",{key:item[key] for key in ("smoke_repair","model","call")})
                if (item.get("id") in {r["id"] for r in rows} and item.get("round")==wave
                        and item.get("reason") in supervisor.REASONS and item.get("target") in ("index","correct","verify","none")
                        and item.get("action") in ("retry","hold")):
                    log("KAGGLE_ITEM_FAILURE",{key:item[key] for key in ("id","round","reason","target","action")})
            old=approved
            approved=verify_wave(report,expected,rows,run_id,wave,old)
            if smoke:
                if wave==0:
                    first_approved=set(approved)
                    assert not first_approved.intersection({"22","23","24","25"}),"SMOKE_FAULT_APPROVED"
                assert "25" not in approved,"SMOKE_PERMANENT_FAULT_APPROVED"
            # Log only known enumeration values and numeric counts, not model text.
            metrics={key:int(value) for key,value in report["model_calls"].items() if key in {"index","correct","verify","index_errors","correct_errors","verify_errors","verify_invalid"}}
            reasons={key:int(value) for key,value in report["reasons"].items() if key in supervisor.REASONS}
            log("KAGGLE_ROUND",{"round":wave,"accepted":len(approved)-len(old),"total_accepted":len(approved),"retry":report["retry"],"unresolved":len(rows)-len(approved),"reasons":reasons,"model_calls":metrics})
            write_result(report["selected"])
            if len(approved)>len(old):
                publish_wave(wave)
                delivered.append(wave)
                log("KAGGLE_SMOKE_DELIVERY" if os.environ.get("RO_KAGGLE_SMOKE")=="1" else "KAGGLE_DEPLOYMENT_PATH_HANDOFF",{"round":wave,"new":len(approved)-len(old),"total":len(approved)})
            if report["retry"]==0:
                # Exhaust the generator so its model and temporary directory contexts close.
                done=run("assert next(RO_ROUNDS,None) is None\nshutil.rmtree(p,ignore_errors=True)\nglobals().pop('EXPECTED_ROWS',None)\nprint('RO_WAVES_DONE')",120)
                assert "RO_WAVES_DONE" in done,"REMOTE_CLEANUP_UNCONFIRMED"
                log("KAGGLE_FINAL_UNRESOLVED",len(rows)-len(approved))
                log("KAGGLE_GPU_WORK_SECONDS",round(time.monotonic()-started,3))
                if not approved:raise RuntimeError("ALL_TRANSLATIONS_FAILED")
                if smoke:
                    log("KAGGLE_SMOKE_COVERAGE",{"first":len(first_approved),"final":len(approved),"delivery_rounds":delivered,"translator_repairs":len(repair_calls),"injected":len(injected),"repaired_ids":sorted(set(approved)&{"22","23","24"}),"permanent_held":"25" not in approved})
                    assert first_approved and len(delivered)>=2 and delivered[0]==0,"SMOKE_MULTI_WAVE_NOT_EXERCISED"
                    assert {"22","23","24"}<=set(approved),"SMOKE_REPAIR_NOT_RESOLVED"
                    assert {"22","23"}<={i for i,_ in repair_calls},"SMOKE_TRANSLATOR_REPAIR_NOT_EXERCISED"
                    assert len(injected)==7,"SMOKE_INJECTION_INCOMPLETE"
                return
        raise RuntimeError("RETRY_LIMIT_EXCEEDED")
    finally:
        # No extra remote execute/shutdown request here: the disconnected
        # websocket client can block for many minutes. The owning session
        # is cancelled and reconciled via the exact Kaggle ID in main().
        log("JUPYTER_EXIT_VIA_SESSION_API",True)
def main():
    api=ext.KaggleApi();api.authenticate();owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert owner and re.fullmatch(r"[A-Za-z0-9_-]+",owner),"ACCOUNT_IDENTITY_INVALID"
    # Production and controlled tests use only the primary account. The worker
    # remains account-neutral for separately authorized deployments, not quota rotation.
    assert owner.casefold()==os.environ.get("RO_KAGGLE_EXPECTED_OWNER","clcocd").casefold(),"ACCOUNT_SLOT_MISMATCH"
    run_id=os.environ["GITHUB_RUN_ID"];marker=pathlib.Path(os.environ["RO_KAGGLE_SESSION_MARKER"])
    ref=owner+"/ro-survivors-korean"
    with api.build_kaggle_client() as client:
        if "--cleanup" in sys.argv:
            cleanup(api,client,marker,run_id);assert clear(api),"ACTIVE_SESSIONS_REMAIN";return
        assert not marker.exists() and clear(api),"ACCOUNT_NOT_IDLE"
        if quota(api)["remaining"]<1800:
            log("KAGGLE_FALLBACK","insufficient GPU time; different provider only");outcome("retry");return
        rows=pending()
        req=ApiGetKernelRequest();req.user_name=owner;req.kernel_slug="ro-survivors-korean"
        d=client.kernels.kernels_api_client.get_kernel(req)
        assert d.metadata.ref==ref and d.metadata.is_private and d.metadata.enable_gpu and not d.metadata.enable_tpu and not d.metadata.enable_internet,"PRIVATE_GPU_NOTEBOOK_NOT_CONFIRMED"
        expected=manifests(api,owner)
        assert set(d.metadata.dataset_data_sources or [])=={m["ref"] for m in expected},"NOTEBOOK_CACHE_INPUTS_CHANGED"
        # Cache profiles must stay consistent with the tested assets.
        profiles=json.loads((ROOT/"colab-profiles.json").read_text())
        assert [p["profile"]["filename"] for p in profiles]==[next(a["name"] for m in expected for a in m["assets"] if a["key"]==key) for key in ("index","correct","verify")]
        assert all(p["profile"]["engine"]=="b12343" for p in profiles),"CACHE_ENGINE_CHANGED"
        smoke=os.environ.get("RO_KAGGLE_SMOKE")=="1"
        names=("pipeline.py","colab-translate.py","colab-review.py","supervisor.py")
        if smoke:names+=("supervisor_smoke.py",)
        modules={name:(ROOT/name).read_text() for name in names}
        bootstrap="import pathlib,sys,tempfile\np=pathlib.Path(tempfile.mkdtemp(prefix='ro-production-code-'))\n"
        bootstrap+="for name,source in "+repr(modules)+".items():\n    (p/name).write_text(source)\nsys.path.insert(0,str(p))\n"
        code=bootstrap+"EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_CACHE="+repr(expected)+"\nEXPECTED_ROWS="+repr(rows)+"\nEXPECTED_SMOKE="+repr(smoke)+"\n"+(ROOT/"kaggle-model.py").read_text()+"\n"+(ROOT/"kaggle-translate-remote.py").read_text()
        compile(code,"production-kaggle","exec")
        for attempt in (1,2,3):
            assert clear(api),"ACCOUNT_NOT_IDLE"
            if quota(api)["remaining"]<1800:
                log("KAGGLE_FALLBACK","insufficient GPU time; different provider only");outcome("retry");return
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
                # Results are already atomic on the runner (and production
                # waves are privately sealed before handoff). Cancel the exact
                # session on every outcome, without another websocket RPC.
                cleanup(api,client,marker,run_id)
            if allocated:
                outcome("allocated");return
            if attempt<3:time.sleep(15)
        assert clear(api),"ACCOUNT_NOT_IDLE"
        log("KAGGLE_FALLBACK","allocation timeout after three confirmed cleanups");outcome("retry")
if __name__=="__main__":
    try:main()
    except Exception as e:
        log("KAGGLE_WORKER_FAILED",str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__)
        raise SystemExit(1) from None
