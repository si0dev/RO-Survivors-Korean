import os,sys,json,pathlib,tempfile,subprocess,hashlib,re,time,shutil
from requests.exceptions import HTTPError
from kaggle.api.kaggle_api_extended import KaggleApi
ROOT=pathlib.Path(__file__).resolve().parent
def log(s):print(s,flush=True)
def cmd(*args):return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True).stdout
def state(x):return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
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
