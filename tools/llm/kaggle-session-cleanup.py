"""Reconcile owned benchmark sessions. Never guess session IDs or delete notebooks."""
import importlib,json,os,pathlib,re,time
ext=importlib.import_module("kaggle.api.kaggle_api_extended")
TERMINAL={"complete","error","failed","cancelled","canceled","cancel_acknowledged"}
IDLE=TERMINAL|{"not_started","notstarted","idle"}
def state(x):return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
def log(s):print(s,flush=True)
def scan(api):
    active=[];page_token=None
    for _ in range(10):
        result=api.kernels_list_with_response(mine=True,page_size=100,page_token=page_token)
        for item in result.kernels or []:
            if not item:continue
            current=state(api.kernels_status(item.ref).status)
            if current not in IDLE:active.append({"ref":item.ref,"status":current})
        page_token=result.next_page_token
        if not page_token:break
    else:raise RuntimeError("ACCOUNT_SCAN_INCOMPLETE")
    return active

def reconcile(api,sdk,ref,version,run_id):
    target=ref+"/"+str(version)
    status=api.kernels_status(target)
    current=state(status.status)
    log("REMOTE_BEFORE="+json.dumps({"ref":target,"status":current}))
    if current in TERMINAL:return True
    owner,slug=ref.split("/")
    req=ext.ApiGetKernelRequest();req.user_name=owner;req.kernel_slug=slug;req.version_label=api._kernel_version_label(str(version))
    detail=sdk.get_kernel(req)
    # Verify the exact version's embedded run identity and private ownership.
    assert detail.metadata.is_private and detail.metadata.ref==ref,"NOTEBOOK_IDENTITY_MISMATCH"
    source=detail.blob.source
    assert re.search(r"EXPECTED_RUN\s*=\s*['\"]"+re.escape(str(run_id))+r"['\"]",source),"NOTEBOOK_RUN_ID_MISMATCH"
    ids=set()
    def collect(obj):
        if obj is None:return
        for field in ("kernel_session_id","kernelSessionId"):
            value=getattr(obj,field,None)
            if isinstance(value,int) and not isinstance(value,bool) and value>0:ids.add(value)
    for obj in (status,detail,detail.metadata,detail.blob):collect(obj)
    req=ext.ApiListKernelSessionOutputRequest();req.user_name=owner;req.kernel_slug=slug;req.version_label=api._kernel_version_label(str(version))
    try:collect(sdk.list_kernel_session_output(req))
    except Exception as e:log("OUTPUT_QUERY_ERROR="+type(e).__name__)
    cancel_sent=len(ids)==1
    if cancel_sent:
        cls=getattr(importlib.import_module(sdk.cancel_kernel_session.__module__),"ApiCancelKernelSessionRequest",None)
        assert cls is not None,"CANCEL_REQUEST_CLASS_UNAVAILABLE"
        req=cls();req.kernel_session_id=ids.pop()
        response=sdk.cancel_kernel_session(req)
        assert not getattr(response,"error_message",None),"KAGGLE_CANCEL_REJECTED"
        log("REMOTE_CANCEL_REQUEST_SENT="+target)
    else:
        log("REMOTE_CANCEL_ID_UNAVAILABLE="+target)
    # A concurrent manual cancellation may have completed during discovery.
    for _ in range(12 if cancel_sent or current in ("cancel_requested","canceling","cancelling") else 1):
        current=state(api.kernels_status(target).status)
        log("REMOTE_AFTER="+json.dumps({"ref":target,"status":current}))
        if current in TERMINAL:return True
        if not cancel_sent and current not in ("cancel_requested","canceling","cancelling"):break
        time.sleep(5)
    return False

def main():
    api=ext.KaggleApi();api.authenticate()
    owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert owner and re.fullmatch(r"[A-Za-z0-9_-]+",owner),"OWNER_INVALID"
    ref=owner+"/ro-survivors-korean"
    targets=[]
    p=os.environ.get("RO_KAGGLE_SESSION_MARKER")
    if p and pathlib.Path(p).is_file():
        marker=json.loads(pathlib.Path(p).read_text())
        assert marker["ref"]==ref and str(marker["run_id"])==os.environ["GITHUB_RUN_ID"],"MARKER_IDENTITY_MISMATCH"
        targets.append((int(marker["version"]),str(marker["run_id"])))
    if os.environ.get("RO_KAGGLE_CLEANUP_KNOWN_TESTS")=="1":
        assert owner.casefold()=="clcocd"
        targets.extend([(11,"46265569608"),(12,"46275307967")])
    log("ACCOUNT_ACTIVE_BEFORE="+json.dumps(scan(api)))
    unresolved=[]
    with api.build_kaggle_client() as client:
        sdk=client.kernels.kernels_api_client
        for version,run_id in dict.fromkeys(targets):
            try:
                if not reconcile(api,sdk,ref,version,run_id):unresolved.append(ref+"/"+str(version))
            except Exception as e:
                log("REMOTE_CLEANUP_ERROR="+type(e).__name__)
                unresolved.append(ref+"/"+str(version))
    active=scan(api)
    log("ACCOUNT_ACTIVE_AFTER="+json.dumps(active))
    log("UNRESOLVED_REMOTE_SESSIONS="+json.dumps(unresolved))
    if unresolved or active:raise SystemExit("REMOTE_CLEANUP_NOT_CONFIRMED")
    log("REMOTE_CLEANUP_CONFIRMED")
if __name__=="__main__":main()
