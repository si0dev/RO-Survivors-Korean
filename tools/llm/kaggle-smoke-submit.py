"""Submit the smoke test to the existing private notebook, not production."""
import os,sys,json,pathlib,tempfile,subprocess,configparser,time,hashlib,re,datetime,signal,traceback
from requests.exceptions import HTTPError
from kaggle.api.kaggle_api_extended import KaggleApi
from colab_cache_layout import profile
ROOT=pathlib.Path(__file__).resolve().parent

def log(s):print(s,flush=True)
def cmd(*args):
    return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True).stdout
def state(x):
    return str(getattr(x,"name",x)).lower().rsplit(".",1)[-1]
def stop(*args):raise InterruptedError("CI_CANCELLED")
signal.signal(signal.SIGTERM,stop)
signal.signal(signal.SIGINT,stop)
def main():
    assert os.environ.get("KAGGLE_API_TOKEN"),"KAGGLE_API_TOKEN_MISSING"
    api=KaggleApi();api.authenticate()
    owner=api.get_config_value(api.CONFIG_NAME_USER)
    assert owner and re.fullmatch(r"[A-Za-z0-9_-]+",owner),"KAGGLE_OWNER_UNKNOWN"
    log("KAGGLE_AUTH_OK")
    matches=[];page_token=None
    for _ in range(10):
        response=api.kernels_list_with_response(mine=True,page_size=100,page_token=page_token)
        for k in response.kernels or []:
            if k and k.title.strip().casefold()=="ro-survivors-korean":
                matches.append(k.ref)
        page_token=response.next_page_token
        if not page_token:break
    else:raise RuntimeError("KAGGLE_NOTEBOOK_LIST_INCOMPLETE")
    assert len(set(matches))==1,"KAGGLE_NOTEBOOK_NOT_UNIQUE_OR_NOT_SAVED"
    ref=matches[0]
    assert ref.split("/")[0].casefold()==owner.casefold(),"KAGGLE_NOTEBOOK_OWNER_MISMATCH"
    log("KAGGLE_NOTEBOOK_FOUND="+ref)
    log("KAGGLE_PHASE=pull_notebook")
    run_id=os.environ["GITHUB_RUN_ID"]
    slug="ro-kaggle-drive-test-"+run_id
    ds=owner+"/"+slug
    created=False
    with tempfile.TemporaryDirectory(prefix="ro-kaggle-ci-") as td:
        root=pathlib.Path(td);root.chmod(0o700)
        notebook=root/"notebook";notebook.mkdir()
        api.kernels_pull(ref,str(notebook),metadata=True)
        meta=json.loads((notebook/"kernel-metadata.json").read_text())
        assert meta["id"].lower()==ref.lower() and meta["is_private"] is True,"NOTEBOOK_MUST_BE_PRIVATE"
        assert meta["kernel_type"]=="notebook","EXPECTED_EXISTING_NOTEBOOK"
        log("KAGGLE_PHASE=notebook_status")
        try:
            st=state(api.kernels_status(ref).status)
        except Exception as e:
            # Existing private notebook was successfully pulled above; no saved
            # run may exist yet (status endpoint 404). A new version is intended.
            if getattr(getattr(e,"response",None),"status_code",None)!=404:raise
            st="not_started"
            log("KAGGLE_NOTEBOOK_STATUS_HTTP_404")
        log("KAGGLE_NOTEBOOK_STATUS="+st)
        assert st in ("complete","error","cancelled","canceled","not_started","notstarted","failed","idle"),"NOTEBOOK_NOT_IDLE"
        # Kaggle returns [""] for an empty source list after dataset deletion.
        def sources(key):
            entries=meta.get(key) or []
            assert isinstance(entries,list) and all(isinstance(v,str) for v in entries),"NOTEBOOK_INVALID_SOURCE_METADATA"
            return {v.strip() for v in entries if v.strip()}
        assert not any(sources(k) for k in ("competition_sources","kernel_sources","model_sources")),"NOTEBOOK_HAS_EXISTING_INPUTS"
        allowed_previous={owner+"/ro-kaggle-drive-test-46222294034",owner+"/ro-kaggle-drive-test-46224041714",owner+"/ro-kaggle-drive-test-46225329721",owner+"/ro-kaggle-drive-test-46229751022"}
        assert sources("dataset_sources").issubset(allowed_previous),"NOTEBOOK_HAS_UNEXPECTED_DATASET_INPUTS"
        log("KAGGLE_NOTEBOOK_PRIVATE_DETAIL_CONFIRMED")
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
            assets.append({"key":key+"-manifest","kind":"manifest","name":"manifest.json","id":manifest["ID"],"size":len(raw),"sha256":hashlib.sha256(raw).hexdigest()})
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
                assets.append({**e,"id":item["ID"],"key":asset_key})
        log("DRIVE_CACHE_PREFLIGHT_OK assets="+str(len(assets)))
        # The status endpoint returns 403 for deleted private datasets.
        # Verify absence independently using the complete authenticated list.
        def own_datasets():
            refs=set();page_token=None
            for _ in range(30):
                response=api.dataset_list_with_response(mine=True,page_size=100,page_token=page_token)
                for item in response.datasets or []:
                    if item:refs.add(item.ref.casefold())
                page_token=response.next_page_token
                if not page_token:return refs
            raise RuntimeError("KAGGLE_DATASET_LIST_INCOMPLETE")
        for old_slug in ("ro-kaggle-drive-test-46221870967","ro-kaggle-probe-46222026451","ro-kaggle-drive-test-46222294034","ro-kaggle-drive-test-46224041714","ro-kaggle-drive-test-46225329721","ro-kaggle-drive-test-46229751022"):
            old_ref=owner+"/"+old_slug
            log("KAGGLE_PHASE=check_previous_dataset "+old_slug)
            if old_ref.casefold() in own_datasets():
                old_state=state(api.dataset_status(old_ref))
                log("KAGGLE_PREVIOUS_DATASET_STATUS="+old_slug+":"+old_state)
                assert old_state in ("ready","error","failed"),"PREVIOUS_DATASET_NOT_READY"
                api.dataset_delete(owner,old_slug,no_confirm=True)
                log("KAGGLE_PREVIOUS_DATASET_DELETED="+old_slug)
            for _ in range(10):
                if old_ref.casefold() not in own_datasets():
                    log("KAGGLE_PREVIOUS_DATASET_REMOVAL_CONFIRMED="+old_slug)
                    break
                time.sleep(3)
            else:raise RuntimeError("PREVIOUS_DATASET_REMOVAL_UNCONFIRMED")
        # Previous non-secret probe demonstrated create access.
        # Refresh immediately before handoff; only the expiring access token
        # is transferred, never the OAuth client secret or refresh token.
        cmd(sys.executable,str(ROOT/"colab-drive-auth.py"))
        cfg=configparser.ConfigParser(interpolation=None);cfg.read(conf)
        token=json.loads(cfg["rocache"]["token"])
        expiry=datetime.datetime.fromisoformat(token["expiry"].replace("Z","+00:00")).timestamp()
        assert expiry>time.time()+2700,"DRIVE_TOKEN_LIFETIME"
        ddir=root/"ticket";ddir.mkdir(mode=0o700)
        ticket=ddir/"ro-drive-ticket.json"
        ticket.write_text(json.dumps({"run_id":run_id,"access_token":token["access_token"],"expires_at":expiry,"assets":assets}))
        ticket.chmod(0o600)
        del token,cfg
        (ddir/"dataset-metadata.json").write_text(json.dumps({"id":ds,"title":"RO temporary Drive test "+run_id,"licenses":[{"name":"other"}]}))
        try:
            # Unique private dataset, removed in finally. No credential in notebook source.
            log("KAGGLE_PHASE=private_drive_ticket_create")
            response=api.dataset_create_new(str(ddir),public=False,quiet=True,convert_to_csv=False)
            assert state(response.status)=="ok","KAGGLE_PRIVATE_DATASET_CREATE_FAILED"
            created=True
            ticket.unlink()
            for attempt in range(36):
                try:
                    s=state(api.dataset_status(ds))
                except HTTPError as e:
                    if attempt>=12 or e.response is None or e.response.status_code not in (403,404):raise
                    s="pending_registration"
                if s=="ready":break
                if s in ("error","failed"):raise RuntimeError("KAGGLE_DATASET_FAILED")
                time.sleep(5)
            else:raise RuntimeError("KAGGLE_DATASET_TIMEOUT")
            log("PRIVATE_DRIVE_TICKET_READY")
            # Embed exact repository source, not credentials, into a notebook cell.
            modules={name:(ROOT/name).read_text() for name in ("pipeline.py","colab-translate.py","colab-review.py")}
            bootstrap="import pathlib,sys\np=pathlib.Path('/tmp/ro-kaggle-code');p.mkdir(exist_ok=True)\n"
            bootstrap+="for name,source in "+repr(modules)+".items():\n    (p/name).write_text(source)\nsys.path.insert(0,str(p))\n"
            code=bootstrap+"EXPECTED_RUN="+repr(run_id)+"\n"+(ROOT/"kaggle-smoke-remote.py").read_text()
            compile(code,"kaggle-smoke","exec")
            nb={"nbformat":4,"nbformat_minor":5,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"}},"cells":[{"cell_type":"code","id":"dual-t4-smoke","metadata":{},"source":code.splitlines(keepends=True),"execution_count":None,"outputs":[]}]}
            name="dual-t4-smoke.ipynb";(notebook/name).write_text(json.dumps(nb))
            meta.update(code_file=name,language="python",kernel_type="notebook",is_private=True,enable_gpu=True,enable_tpu=False,enable_internet=True,machine_shape="NvidiaTeslaT4",dataset_sources=[ds],competition_sources=[],kernel_sources=[],model_sources=[])
            # A pulled notebook carries its old Docker image, which can pin a
            # CPU image even when the machine shape requests T4 GPUs.
            old_image=meta.pop("docker_image",None)
            meta.pop("docker_image_pinning_type",None)
            log("KAGGLE_PREVIOUS_IMAGE_KIND="+("gpu" if old_image and "gpu" in str(old_image).lower() else "cpu" if old_image and "cpu" in str(old_image).lower() else "other" if old_image else "none"))
            log("KAGGLE_IMAGE_SELECTION=accelerator_default")
            (notebook/"kernel-metadata.json").write_text(json.dumps(meta))
            log("KAGGLE_PHASE=notebook_push")
            pushed=api.kernels_push(str(notebook),timeout="3600",acc="NvidiaTeslaT4")
            assert pushed and not pushed.error and pushed.versionNumber and not pushed.invalidDatasetSources,"KAGGLE_PUSH_FAILED"
            version=int(pushed.versionNumber)
            log("KAGGLE_SUBMITTED version="+str(version)+" url=https://www.kaggle.com/code/"+ref)
            version_ref=ref+"/"+str(version)
            for attempt in range(300):
                try:
                    s=state(api.kernels_status(version_ref).status)
                except Exception as e:
                    if attempt>=8 or getattr(getattr(e,"response",None),"status_code",None)!=404:raise
                    s="pending_status_registration"
                log("KAGGLE_STATUS="+s)
                if s=="complete":break
                if s in ("error","failed","cancelled","canceled"):
                    diagnostics=root/"diagnostics";diagnostics.mkdir()
                    try:
                        api.kernels_output(version_ref,str(diagnostics),file_pattern=r"(?i)(?:^|/)[^/]*\.(?:log|txt)$",force=True,quiet=True)
                        for p in diagnostics.rglob("*"):
                            if not p.is_file():continue
                            body=p.read_text(errors="replace").replace(chr(92)+chr(34),chr(34)).replace(chr(92)+"n","\n")
                            for m in re.finditer(r'"test_failed"\s*:\s*"([A-Za-z0-9_]{1,100})"',body):
                                log("KAGGLE_REMOTE_FAILURE="+m.group(1))
                    except Exception as e:log("KAGGLE_DIAGNOSTIC_FETCH_FAILED="+type(e).__name__)
                    raise RuntimeError("KAGGLE_RUN_"+s.upper())
                time.sleep(15)
            else:raise RuntimeError("KAGGLE_POLL_TIMEOUT")
            out=root/"output";out.mkdir()
            api.kernels_output(version_ref,str(out),file_pattern=r"(^|/)ro-kaggle-report\.json$",force=True,quiet=True)
            report=json.loads((out/"ro-kaggle-report.json").read_text())
            assert report["run_id"]==run_id and len(report["copies"])==len(assets) and len(report["models"])==3
            assert report["overlap_seconds"]>0 and report["input_count"]==len(report["rows"])==200
            assert len({r["source"] for r in report["rows"]})==200
            for m in report["models"]:log("MODEL_RESULT="+json.dumps(m,ensure_ascii=False))
            for c in report["copies"]:log("DRIVE_RESULT="+json.dumps(c,ensure_ascii=False))
            for r in report["rows"]:log("TRANSLATION_RESULT="+json.dumps(r,ensure_ascii=False))
            log("KAGGLE_TEST_RESULT="+json.dumps({k:report[k] for k in ("benchmark_kind","input_count","elapsed_seconds","copy_wall_seconds","copy_workers","overlap_seconds","verified","dual_gpu_snapshot","final_gpu_snapshot","stage_metrics","parallel_wall_seconds","parallel_serial_estimate_seconds","status_counts")},ensure_ascii=False))
        finally:
            if created:
                # Deletion is restricted to the unique per-run private dataset.
                for _ in range(36):
                    try:
                        api.dataset_delete(owner,slug,no_confirm=True)
                        break
                    except HTTPError as e:
                        if e.response is None or e.response.status_code not in (403,404):raise
                        time.sleep(5)
                else:raise RuntimeError("PRIVATE_DRIVE_TICKET_DELETE_FAILED")
                for _ in range(10):
                    if ds.casefold() not in own_datasets():
                        log("PRIVATE_DRIVE_TICKET_DELETED")
                        break
                    time.sleep(3)
                else:raise RuntimeError("PRIVATE_DRIVE_TICKET_REMOVAL_UNCONFIRMED")
if __name__=="__main__":
    try:main()
    except Exception as e:
        code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
        status=getattr(getattr(e,"response",None),"status_code",None)
        log("KAGGLE_SMOKE_FAILED="+code+(" HTTP="+str(status) if isinstance(status,int) else ""))
        raise SystemExit(1) from None
