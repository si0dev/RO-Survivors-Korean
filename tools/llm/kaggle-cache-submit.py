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
    load_only=os.environ.get("RO_KAGGLE_LOAD_ONLY","0")=="1"
    load_plan=os.environ.get("RO_KAGGLE_LOAD_PLAN","comparison")
    assert load_plan in ("comparison","overlap_split"),"LOAD_PLAN_INVALID"
    resume_version=os.environ.get("RO_KAGGLE_RESUME_VERSION","")
    resume_run=os.environ.get("RO_KAGGLE_RESUME_RUN_ID","")
    assert bool(resume_version)==bool(resume_run),"RESUME_ID_PAIR_REQUIRED"
    # Loading-only recovery is validated by the report kind, run ID and plan below.
    if resume_version:
        assert resume_version.isdecimal() and resume_run.isdecimal(),"RESUME_ID_INVALID"
    poll_limit=int(os.environ.get("RO_KAGGLE_POLL_ATTEMPTS","300"))
    assert 1<=poll_limit<=1000,"POLL_LIMIT_INVALID"
    queue_limit=int(os.environ.get("RO_KAGGLE_QUEUE_SECONDS","600"))
    assert 60<=queue_limit<=10800,"QUEUE_LIMIT_INVALID"
    resume_submitted_at=os.environ.get("RO_KAGGLE_RESUME_SUBMITTED_AT","")
    if resume_submitted_at:
        assert resume_version,"RESUME_TIMESTAMP_REQUIRES_VERSION"
        submitted_time=datetime.datetime.fromisoformat(resume_submitted_at.replace("Z","+00:00"))
        assert submitted_time.tzinfo is not None,"RESUME_TIMESTAMP_REQUIRES_TIMEZONE"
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
        idle_states=("complete","error","cancelled","canceled","cancel_acknowledged","not_started","notstarted","failed","idle")
        required_terminal_version=os.environ.get("RO_KAGGLE_REQUIRE_TERMINAL_VERSION","")
        if required_terminal_version:
            assert required_terminal_version.isdecimal() and not resume_version,"TERMINAL_PREFLIGHT_INVALID"
            prior_ref=ref+"/"+required_terminal_version
            # Check the precise previous version before creating any new GPU request.
            for _ in range(12):
                prior=state(api.kernels_status(prior_ref).status)
                st=state(api.kernels_status(ref).status)
                log("KAGGLE_PREVIOUS_VERSION="+required_terminal_version+" status="+prior+" latest="+st)
                if prior in ("complete","error","failed","cancelled","canceled","cancel_acknowledged") and st in idle_states:break
                if prior not in ("cancel_requested","cancelling","canceling"):raise RuntimeError("PREVIOUS_KAGGLE_VERSION_STILL_ACTIVE")
                time.sleep(5)
            else:raise RuntimeError("PREVIOUS_KAGGLE_CANCELLATION_UNCONFIRMED")
            active=[];page_token=None
            for _ in range(10):
                page=api.kernels_list_with_response(mine=True,page_size=100,page_token=page_token)
                for item in page.kernels or []:
                    if not item:continue
                    current=state(api.kernels_status(item.ref).status)
                    if current not in idle_states:active.append({"ref":item.ref,"status":current})
                page_token=page.next_page_token
                if not page_token:break
            else:raise RuntimeError("KAGGLE_NOTEBOOK_LIST_INCOMPLETE")
            log("KAGGLE_ACTIVE_NOTEBOOKS="+json.dumps(active))
            assert not active,"KAGGLE_OTHER_ACTIVE_NOTEBOOK"
            quota=api.quota_view().gpu_quota
            assert quota,"KAGGLE_GPU_QUOTA_UNAVAILABLE"
            remaining=(quota.total_time_allowed-quota.time_used).total_seconds()
            log("KAGGLE_GPU_QUOTA_REMAINING_SECONDS="+str(round(remaining)))
            assert remaining>=1200,"KAGGLE_GPU_QUOTA_INSUFFICIENT"
        if not resume_version:
            assert st in idle_states,"NOTEBOOK_NOT_IDLE"
        else:
            # Resume only an explicitly identified version. Never submit another
            # version while an existing run is queued or running.
            prior=state(api.kernels_status(ref+"/"+resume_version).status)
            log("KAGGLE_RESUME_STATUS="+prior)
            if prior in ("cancelled","canceled","cancel_acknowledged"):
                assert st in idle_states,"NOTEBOOK_NOT_IDLE"
                log("KAGGLE_RESUME_CANCELLED_NEW_SUBMISSION")
                resume_version="";resume_run="";resume_submitted_at=""
            else:
                assert prior in ("queued","running","complete","initializing","pending","starting","submitted"),"KAGGLE_RESUME_UNEXPECTED_STATUS"
        # Kaggle returns [""] for an empty source list after dataset deletion.
        def sources(key):
            entries=meta.get(key) or []
            assert isinstance(entries,list) and all(isinstance(v,str) for v in entries),"NOTEBOOK_INVALID_SOURCE_METADATA"
            return {v.strip() for v in entries if v.strip()}
        assert not any(sources(k) for k in ("competition_sources","kernel_sources","model_sources")),"NOTEBOOK_HAS_EXISTING_INPUTS"
        allowed_previous={owner+"/ro-kaggle-drive-test-46222294034",owner+"/ro-kaggle-drive-test-46224041714",owner+"/ro-kaggle-drive-test-46225329721",owner+"/ro-kaggle-drive-test-46229751022"}
        allowed_previous.add(owner+"/ro-kaggle-drive-test-46236904555")
        assert all(v in allowed_previous or re.fullmatch(re.escape(owner)+r"/ro-model-cache-(?:index|correct|verify|engine)-[a-f0-9]{16}",v) for v in sources("dataset_sources")),"NOTEBOOK_HAS_UNEXPECTED_DATASET_INPUTS"
        log("KAGGLE_NOTEBOOK_PRIVATE_DETAIL_CONFIRMED")
        from kaggle_model_cache import cache_ref,verify_inventory,ready
        load_mode=os.environ.get("RO_KAGGLE_CACHE_MODE","direct")
        assert load_mode in ("direct","local"),"CACHE_LOAD_MODE_INVALID"
        raw_manifest=os.environ.get("RO_KAGGLE_CACHE_MANIFEST")
        if raw_manifest:
            expected=json.loads(raw_manifest)
        else:
            # Read only the four small manifests from the already-built datasets.
            refs=json.loads(os.environ["RO_KAGGLE_CACHE_REFS"])
            assert set(refs)=={"index","correct","verify","engine"},"CACHE_REFS_INVALID"
            expected=[]
            for group,slug in refs.items():
                assert re.fullmatch(r"ro-model-cache-"+group+r"-[a-f0-9]{16}",slug),"CACHE_SLUG_INVALID"
                ref_cache=owner+"/"+slug
                ready(api,ref_cache)
                name="ro-cache-"+group+".json"
                d=root/("manifest-"+group);d.mkdir()
                api.dataset_download_file(ref_cache,name,path=str(d),force=True,quiet=True,unzip=True)
                files=list(d.rglob(name))
                assert len(files)==1,"CACHE_MANIFEST_NOT_FOUND"
                m=json.loads(files[0].read_text())
                assert m["group"]==group and cache_ref(owner,m)==ref_cache,"CACHE_MANIFEST_REF_MISMATCH"
                expected.append({"ref":ref_cache,**m})
        log("CACHE_LOAD_MODE="+load_mode)
        assert len(expected)==4 and {m["group"] for m in expected}=={"index","correct","verify","engine"},"CACHE_GROUPS_INVALID"
        assets=[]
        for m in expected:
            ref_check=cache_ref(owner,{k:v for k,v in m.items() if k!="ref"})
            assert m["ref"]==ref_check,"CACHE_REF_MISMATCH"
            ready(api,m["ref"]);verify_inventory(api,m["ref"],m)
            assets.extend(m["assets"])
        assert len(assets)==8 and len({a["key"] for a in assets})==8,"CACHE_ASSET_COUNT_INVALID"
        log("KAGGLE_CACHE_ONLY_READY assets=8 datasets=4 drive_access=disabled")
        if resume_version:
            version_ref=ref+"/"+resume_version
            # Version 9 was submitted by the specified earlier GitHub run.
            # Validate that its report belongs to that run, not this observer.
            run_id=resume_run
            log("KAGGLE_RESUMED version="+resume_version+" original_run="+run_id)
        else:
            if load_only and load_plan=="overlap_split":
                raise RuntimeError("GPU_SUBMISSION_PAUSED_UNTIL_REMOTE_CANCELLATION_VERIFIED")
            if load_only:
                # Reuse the exact tested GPU loader, without importing the translation pipeline.
                shared=(ROOT/"kaggle-smoke-remote.py").read_text()
                helpers,sep,_=shared.partition("\ndef run():\n")
                assert sep and "class Model:" in helpers,"GPU_LOADER_SOURCE_INVALID"
                remote_name="kaggle-overlap-load-remote.py" if load_plan=="overlap_split" else "kaggle-load-benchmark-remote.py"
                code="EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_CACHE="+repr(expected)+"\n"+helpers+"\n"+(ROOT/remote_name).read_text()
            else:
                # Embed exact repository source, not credentials, into a notebook cell.
                modules={name:(ROOT/name).read_text() for name in ("pipeline.py","colab-translate.py","colab-review.py")}
                bootstrap="import pathlib,sys\np=pathlib.Path('/tmp/ro-kaggle-code');p.mkdir(exist_ok=True)\n"
                bootstrap+="for name,source in "+repr(modules)+".items():\n    (p/name).write_text(source)\nsys.path.insert(0,str(p))\n"
                code=bootstrap+"EXPECTED_RUN="+repr(run_id)+"\nEXPECTED_CACHE="+repr(expected)+"\nCACHE_LOAD_MODE="+repr(load_mode)+"\n"+(ROOT/"kaggle-smoke-remote.py").read_text()
            compile(code,"kaggle-smoke","exec")
            nb={"nbformat":4,"nbformat_minor":5,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"}},"cells":[{"cell_type":"code","id":"dual-t4-smoke","metadata":{},"source":code.splitlines(keepends=True),"execution_count":None,"outputs":[]}]}
            name="dual-t4-smoke.ipynb";(notebook/name).write_text(json.dumps(nb))
            meta.update(code_file=name,language="python",kernel_type="notebook",is_private=True,enable_gpu=True,enable_tpu=False,enable_internet=False,machine_shape="NvidiaTeslaT4",dataset_sources=[m["ref"] for m in expected],competition_sources=[],kernel_sources=[],model_sources=[])
            # A pulled notebook carries its old Docker image, which can pin a
            # CPU image even when the machine shape requests T4 GPUs.
            old_image=meta.pop("docker_image",None)
            meta.pop("docker_image_pinning_type",None)
            log("KAGGLE_PREVIOUS_IMAGE_KIND="+("gpu" if old_image and "gpu" in str(old_image).lower() else "cpu" if old_image and "cpu" in str(old_image).lower() else "other" if old_image else "none"))
            log("KAGGLE_IMAGE_SELECTION=accelerator_default")
            (notebook/"kernel-metadata.json").write_text(json.dumps(meta))
            log("KAGGLE_PHASE=notebook_push")
            pushed=api.kernels_push(str(notebook),timeout="1200" if load_only else "3600",acc="NvidiaTeslaT4")
            assert pushed and not pushed.error and pushed.versionNumber and not pushed.invalidDatasetSources,"KAGGLE_PUSH_FAILED"
            version=int(pushed.versionNumber)
            marker=os.environ.get("RO_KAGGLE_SESSION_MARKER")
            if marker:
                p=pathlib.Path(marker)
                tmp=p.with_suffix(".tmp")
                tmp.write_text(json.dumps({"ref":ref,"version":version,"run_id":run_id}))
                tmp.replace(p)
            log("KAGGLE_SUBMITTED version="+str(version)+" url=https://www.kaggle.com/code/"+ref)
            version_ref=ref+"/"+str(version)
        queued_since=None
        original_queue_age=max(0,time.time()-submitted_time.timestamp()) if resume_submitted_at else 0
        last_queue_log=-60
        for attempt in range(poll_limit):
            try:
                s=state(api.kernels_status(version_ref).status)
            except Exception as e:
                if attempt>=8 or getattr(getattr(e,"response",None),"status_code",None)!=404:raise
                s="pending_status_registration"
            log("KAGGLE_STATUS="+s)
            if s=="complete":break
            if s in ("queued","pending_status_registration","initializing","pending","starting","submitted","new_script"):
                if queued_since is None:queued_since=time.monotonic()-original_queue_age
                queue_age=time.monotonic()-queued_since
                if queue_age-last_queue_log>=60:
                    log("KAGGLE_QUEUE_WAIT_SECONDS="+str(round(queue_age))+" limit="+str(queue_limit))
                    last_queue_log=queue_age
                if queue_age>=queue_limit:
                    latest=api.kernels_status(version_ref)
                    current=state(latest.status)
                    log("KAGGLE_QUEUE_DEADLINE_STATUS="+current+" failure_present="+str(bool(latest.failure_message)))
                    if current not in ("queued","initializing","pending","starting","submitted","new_script","pending_status_registration"):
                        queued_since=None;original_queue_age=0;last_queue_log=-60
                        continue
                    # Public status does not expose a cancellable session ID.
                    # Never guess one or submit another version.
                    log("KAGGLE_REMOTE_PENDING="+version_ref+" original_run="+run_id)
                    log("::error::Kaggle scheduler has not allocated a GPU; remote request remains active. No automatic resubmission.")
                    raise RuntimeError("KAGGLE_GPU_QUEUE_TIMEOUT_REMOTE_RETAINED")
            else:queued_since=None;original_queue_age=0;last_queue_log=-60
            if s in ("error","failed","cancelled","canceled","cancel_acknowledged","cancel_requested"):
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
        else:
            # The official CLI has no supported cancel operation for an individual
            # version. Preserve the reference for recovery instead of deleting
            # the notebook or submitting a duplicate.
            log("KAGGLE_REMOTE_PENDING="+version_ref+" original_run="+run_id)
            raise RuntimeError("KAGGLE_POLL_TIMEOUT_REMOTE_RETAINED")
        out=root/"output";out.mkdir()
        if load_only:
            api.kernels_output(version_ref,str(out),file_pattern=r"(^|/)ro-kaggle-load-report\.json$",force=True,quiet=True)
            report=json.loads((out/"ro-kaggle-load-report.json").read_text())
            assert report["run_id"]==run_id and report["kind"]=="local_copy_and_gpu_load_only","LOAD_REPORT_INVALID"
            assert report["inference_requests"]==0 and [r["workers"] for r in report["rounds"]]==([3] if load_plan=="overlap_split" else [3,1]),"LOAD_BENCHMARK_SCOPE_INVALID"
            if load_plan=="overlap_split":
                r=report["rounds"][0]
                assert r["mode"]=="parallel_copy_and_load" and r["dual_load_overlap_seconds"]>=0
                probe=r["split_probe"]
                assert probe["status"] in ("loaded","failed"),"SPLIT_PROBE_MISSING"
                if probe["status"]=="loaded":
                    m=probe["model"]
                    assert m["gpu"]=="0+1" and m["offloaded_layers"][0]==m["offloaded_layers"][1]
                    assert len(m["vram_by_gpu_mib"])==2 and min(m["vram_by_gpu_mib"].values())>0
                    assert len(probe["all_three_snapshot"])==2
                log("SPLIT_PROBE_RESULT="+json.dumps(probe,ensure_ascii=False))
            expected_models={a["key"]:a for a in assets if a["kind"]=="model"}
            assert set(expected_models)=={"index","correct","verify"}
            for r in report["rounds"]:
                assert len(r["copies"])==len(r["models"])==3 and set(c["key"] for c in r["copies"])==set(expected_models)
                assert r["copy_wall_seconds"]>0 and r["load_wall_seconds"]>0
                for c in r["copies"]:
                    a=expected_models[c["key"]]
                    assert c["sha256"]==a["sha256"] and c["bytes"]==a["size"],"COPY_VERIFICATION_FAILED"
                assert [m["gpu"] for m in r["models"]]==[0,1,0]
                assert all(m["offloaded_layers"][0]==m["offloaded_layers"][1] and m["vram_mib"]>5500 for m in r["models"])
                log("LOAD_BENCHMARK_ROUND="+json.dumps(r,ensure_ascii=False))
            log("LOAD_BENCHMARK_RESULT="+json.dumps(report,ensure_ascii=False))
            return
        api.kernels_output(version_ref,str(out),file_pattern=r"(^|/)ro-kaggle-report\.json$",force=True,quiet=True)
        report=json.loads((out/"ro-kaggle-report.json").read_text())
        assert report["run_id"]==run_id and len(report["copies"])==len(assets) and len(report["models"])==3
        assert report["overlap_seconds"]>0 and report["input_count"]==len(report["rows"])==200
        assert report["cache_mode"]==("kaggle_local_disk" if load_mode=="local" else "kaggle_read_only") and report["copy_wall_seconds"]==0,"CACHE_ONLY_TEST_NOT_CONFIRMED"
        if load_mode=="local":
            assert report["cache_local_copy_seconds"]>0 and sum(c["source"]=="kaggle_input_to_local" for c in report["copies"])==3,"LOCAL_COPY_TEST_NOT_CONFIRMED"
        assert len({r["source"] for r in report["rows"]})==200
        for m in report["models"]:log("MODEL_RESULT="+json.dumps(m,ensure_ascii=False))
        for c in report["copies"]:log("CACHE_RESULT="+json.dumps(c,ensure_ascii=False))
        for r in report["rows"]:log("TRANSLATION_RESULT="+json.dumps(r,ensure_ascii=False))
        log("KAGGLE_TEST_RESULT="+json.dumps({k:report[k] for k in ("benchmark_kind","input_count","elapsed_seconds","copy_wall_seconds","copy_workers","cache_mode","cache_verify_seconds","cache_local_copy_seconds","overlap_seconds","verified","dual_gpu_snapshot","final_gpu_snapshot","stage_metrics","parallel_wall_seconds","parallel_serial_estimate_seconds","status_counts")},ensure_ascii=False))
if __name__=="__main__":
    try:main()
    except Exception as e:
        code=str(e) if re.fullmatch(r"[A-Z0-9_]+",str(e)) else type(e).__name__
        status=getattr(getattr(e,"response",None),"status_code",None)
        log("KAGGLE_SMOKE_FAILED="+code+(" HTTP="+str(status) if isinstance(status,int) else ""))
        raise SystemExit(1) from None
