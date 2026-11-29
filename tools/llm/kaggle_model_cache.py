"""Content-addressed private Kaggle cache, one independent dataset per model/engine."""
import os,sys,json,pathlib,tempfile,subprocess,hashlib,re,time,shutil
from requests.exceptions import HTTPError
from kaggle.api.kaggle_api_extended import KaggleApi
from colab_cache_layout import profile
ROOT=pathlib.Path(__file__).resolve().parent
def log(s):print(s,flush=True)
def cmd(*args):return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True).stdout
def state(x):return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
def auth():
    api=KaggleApi();api.authenticate()
    owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert owner and re.fullmatch(r"[A-Za-z0-9_-]+",owner),"KAGGLE_OWNER_UNKNOWN"
    return api,owner
def inventory(api):
    found={};page=None
    for _ in range(30):
        result=api.dataset_list_with_response(mine=True,page_size=100,page_token=page)
        for item in result.datasets or []:
            if item:found[item.ref.casefold()]=item
        page=result.next_page_token
        if not page:return found
    raise RuntimeError("KAGGLE_DATASET_LIST_INCOMPLETE")
def ready(api,ref):
    # Large private model uploads may take several minutes to become visible.
    # Only retry registration-like statuses on this known, owned cache reference.
    for attempt in range(180):
        try:status=state(api.dataset_status(ref))
        except HTTPError as e:
            code=e.response.status_code if e.response is not None else None
            if code not in (403,404,429,500,502,503,504):raise
            status="registering_http_"+str(code)
        if status=="ready":return
        if status in ("error","failed"):raise RuntimeError("KAGGLE_CACHE_DATASET_FAILED")
        if attempt%6==0:log("CACHE_DATASET_STATUS="+ref+":"+status)
        time.sleep(5)
    raise RuntimeError("KAGGLE_CACHE_DATASET_TIMEOUT")
def group_manifest(group,assets):
    return {"schema":1,"group":group,"assets":[{"key":a["key"],"name":a["name"],"kind":a["kind"],"size":a["size"],"sha256":a["sha256"],"file":a["key"]+"-"+a["name"]+(".bin" if a["kind"] in ("llama","cudart") else "")} for a in assets]}
def manifest_bytes(m):
    # The handoff adds the dataset locator; it is not part of the stored content.
    return json.dumps({k:v for k,v in m.items() if k!="ref"},sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
def cache_ref(owner,m):return owner+"/ro-model-cache-"+m["group"]+"-"+hashlib.sha256(manifest_bytes(m)).hexdigest()[:16]
def verify_inventory(api,ref,m):
    expected={a["file"]:a["size"] for a in m["assets"]}
    expected["ro-cache-"+m["group"]+".json"]=len(manifest_bytes(m))
    for attempt in range(12):
        actual={};page=None
        for _ in range(10):
            response=api.dataset_list_files(ref,page_token=page,page_size=100)
            assert not response.error_message,"KAGGLE_CACHE_LIST_FAILED"
            for f in response.files or []:
                actual[f.name]=int(f.total_bytes)
            page=response.next_page_token
            if not page:break
        else:raise RuntimeError("KAGGLE_CACHE_FILE_LIST_INCOMPLETE")
        if actual==expected:break
        if attempt in (0,11):
            log("CACHE_FILE_INVENTORY_DIFF="+json.dumps({"ref":ref,"expected":expected,"actual":actual},sort_keys=True))
        if attempt<11:time.sleep(5)
    else:raise RuntimeError("KAGGLE_CACHE_FILE_INVENTORY_MISMATCH")
    # Only reuse owned datasets with the exact immutable content manifest.
    with tempfile.TemporaryDirectory(prefix="ro-cache-meta-") as td:
        name="ro-cache-"+m["group"]+".json"
        api.dataset_download_file(ref,name,path=td,force=True,quiet=True,unzip=True)
        files=list(pathlib.Path(td).rglob(name))
        assert len(files)==1 and files[0].read_bytes()==manifest_bytes(m),"KAGGLE_CACHE_MANIFEST_MISMATCH"
def preflight():
    conf=pathlib.Path(os.environ["RO_CACHE_TMP"])/"drive.conf"
    def rc(*args):return cmd("rclone","--config",str(conf),*args)
    def listing(path):return {x["Name"]:x for x in json.loads(rc("lsjson",path,"--files-only"))}
    profiles=json.loads((ROOT/"colab-profiles.json").read_text())
    assets=[];seen={}
    for key,row in zip(("index","correct","verify"),profiles):
        spec=profile(row["profile"])
        remote=spec["model_remote"];items=listing(remote)
        raw=rc("cat",remote+"/manifest.json")
        d=json.loads(raw)
        assert d["schema"]==2 and d["repo"]==spec["repo"] and d["engine"]==spec["engine"]
        assert {e["kind"] for e in d["files"]}=={"model","llama","cudart"} and len(d["files"])==3
        manifest=items["manifest.json"]
        assets.append({"key":key+"-manifest","kind":"manifest","name":"manifest.json","id":manifest["ID"],"size":len(raw),"sha256":hashlib.sha256(raw).hexdigest(),"remote":remote+"/manifest.json"})
        for e in d["files"]:
            kind=e["kind"];name=e["name"]
            assert pathlib.PurePath(name).name==name and re.fullmatch(r"[0-9a-f]{64}",e["sha256"])
            if kind=="model":
                assert name==spec["filename"] and e["size"]>=spec["min_bytes"]
                item=items[name];asset_key=key
            else:
                item=listing(spec["engine_remote"])[name];asset_key=kind
                if kind in seen:
                    assert seen[kind]==(name,e["size"],e["sha256"],item["ID"])
                    continue
                seen[kind]=(name,e["size"],e["sha256"],item["ID"])
            assert item["Size"]==e["size"] and item["ID"]
            assets.append({**e,"id":item["ID"],"key":asset_key,"remote":(remote if kind=="model" else spec["engine_remote"])+"/"+name})
    log("DRIVE_CACHE_PREFLIGHT_OK assets="+str(len(assets)))
    return assets,conf
def build():
    api,owner=auth()
    assets,conf=preflight()
    output=[];started=time.monotonic()
    # Diagnose the previous engine dataset without deleting it or touching models.
    previous_engine=owner+"/ro-model-cache-engine-3a9d7338b447c95d"
    if previous_engine.casefold() in inventory(api):
        try:
            page=api.dataset_list_files(previous_engine,page_size=100)
            log("CACHE_PREVIOUS_ENGINE_FILES="+json.dumps({f.name:int(f.total_bytes) for f in (page.files or [])},sort_keys=True))
        except HTTPError as e:
            log("CACHE_PREVIOUS_ENGINE_LIST_HTTP="+str(e.response.status_code if e.response is not None else "unknown"))
    for group in ("index","correct","verify","engine"):
        selected=[a for a in assets if (a["key"] in ("llama","cudart") if group=="engine" else a["key"] in (group,group+"-manifest"))]
        assert len(selected)==2,"CACHE_GROUP_INCOMPLETE"
        m=group_manifest(group,selected);ref=cache_ref(owner,m)
        if ref.casefold() in inventory(api):
            ready(api,ref);verify_inventory(api,ref,m)
            log("CACHE_REUSE="+ref)
        else:
            with tempfile.TemporaryDirectory(prefix="ro-model-cache-") as td:
                folder=pathlib.Path(td)
                required=sum(a["size"] for a in selected)+1024**3
                assert shutil.disk_usage(folder).free>=required,"CACHE_STAGING_DISK_INSUFFICIENT"
                for a,entry in zip(selected,m["assets"]):
                    dst=folder/entry["file"]
                    log("CACHE_DOWNLOAD_START="+a["name"]+" size_bytes="+str(a["size"]))
                    subprocess.run(["rclone","--config",str(conf),"copyto",a["remote"],str(dst),"--stats","30s","--stats-one-line","--stats-log-level","NOTICE","--transfers","1","--multi-thread-streams","0"],check=True)
                    with dst.open("rb") as f:digest=hashlib.file_digest(f,"sha256").hexdigest()
                    assert dst.stat().st_size==a["size"] and digest==a["sha256"],"CACHE_STAGING_HASH_MISMATCH"
                    log("CACHE_DOWNLOAD_VERIFIED="+entry["file"])
                (folder/("ro-cache-"+group+".json")).write_bytes(manifest_bytes(m))
                (folder/"dataset-metadata.json").write_text(json.dumps({"id":ref,"title":"RO model cache "+group+" "+ref[-16:],"licenses":[{"name":"other"}],"description":"Private immutable cache for RO translation; original model licenses apply."}))
                log("CACHE_UPLOAD_START="+ref)
                response=api.dataset_create_new(str(folder),public=False,quiet=False,convert_to_csv=False)
                assert state(response.status)=="ok","KAGGLE_CACHE_CREATE_FAILED"
                log("CACHE_PRIVATE_CREATE_ACCEPTED="+ref)
            ready(api,ref);verify_inventory(api,ref,m)
            log("CACHE_UPLOAD_VERIFIED="+ref)
        output.append({"ref":ref,**m})
    assert len(output)==4 and sum(len(m["assets"]) for m in output)==8
    payload=json.dumps(output,separators=(",",":"),ensure_ascii=True)
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:f.write("manifest="+payload+"\n")
    log("CACHE_BUILD_COMPLETE datasets=4 assets=8 seconds="+str(round(time.monotonic()-started,2)))
if __name__=="__main__":
    try:build()
    except Exception as e:
        code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
        status=getattr(getattr(e,"response",None),"status_code",None)
        log("CACHE_BUILD_FAILED="+code+(" HTTP="+str(status) if isinstance(status,int) else ""))
        raise SystemExit(1) from None
