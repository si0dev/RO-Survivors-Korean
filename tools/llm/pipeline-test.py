import importlib.util,json,os,pathlib,re,signal,sys,tempfile,types,unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("pipeline",ROOT/"pipeline.py")
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
class Contract(unittest.TestCase):
    def test_payloads_and_reference_isolation(self):
        row={"id":"1","source":"Damage +2","context":"game","terms":{},"draft":"피해 +2","corrected":"피해량 +2","reference":"SECRET"}
        review=p.load("colab-review")
        for stage in ("index","correct","verify"):
            code=p.payload([row],"marker=",stage,review)
            compile(code,stage,"exec")
            self.assertNotIn("SECRET",code)
        self.assertNotIn('"draft"',p.payload([row],"marker=","index",review).split("rows=json.loads(")[1])
    def test_audit_reference_isolation(self):
        row={"id":"1","source":"Damage +2","context":"game","terms":{},"draft":"피해 +2","corrected":"피해량 +2"}
        review=p.load("colab-review")
        for stage in ("index","correct","verify"):
            code=p.payload([row],"marker=",stage,review,{"1":"PRIVATE_BASELINE"})
            compile(code,stage,"exec")
            self.assertEqual("PRIVATE_BASELINE" in code,stage=="verify")
        code=p.payload([row],"marker=","verify",review)
        self.assertNotIn("audit_reference",code)
    def test_single_session_batch_sources(self):
        import live_audit_session as s
        bootstrap={k:"x" for k in ("RCLONE_DRIVE_ID","RCLONE_ZIP_SHA","MANIFEST_SHA","CACHE_SPEC")}
        for stage in s.MODELS:
            compile(s.start_source(bootstrap,"/tmp/test",stage,"READY"),"start","exec")
            code,marker=s.batch_source(stage,"print('test')","marker")
            compile(code,"batch","exec")
            self.assertIn("builtins._ro_audit_model",code)
            self.assertNotIn("subprocess.Popen",code)
            self.assertNotIn("new -s",code)
            compile(s.stop_source(stage,"DONE"),"stop","exec")
    def test_gate_and_fallback(self):
        row={"id":"1","source":"Damage +2","terms":{},"draft":"피해 +2","corrected":"피해 +3","index_status":"COMPLETED","correction_status":"COMPLETED"}
        self.assertEqual(p.choose(row,{"original":"ACCEPT","corrected":"ACCEPT"})["ko"],row["draft"])
        self.assertEqual(p.choose(row,{"original":"REJECT","corrected":"ACCEPT"})["status"],"REVIEW_REQUIRED")
        row["corrected"]="피해량 +2"
        self.assertEqual(p.choose(row,{"original":"REJECT","corrected":"ACCEPT"})["ko"],row["corrected"])
    def test_transport_error_is_not_a_quality_rejection(self):
        row={"id":"1","source":"Damage +2","terms":{},"draft":"피해 +2","corrected":"피해량 +2","index_status":"COMPLETED","correction_status":"COMPLETED"}
        self.assertEqual(p.choose(row,{"original":"ERROR","corrected":"REJECT"})["status"],"MODEL_INCOMPLETE")
        self.assertEqual(p.choose(row,{"original":"REJECT","corrected":"REJECT"})["status"],"REVIEW_REQUIRED")
        self.assertEqual(p.choose(row,{"original":"ACCEPT","corrected":"ERROR"})["status"],"MODEL_VERIFIED")
    def test_approved_term_required(self):
        self.assertTrue(p.quality_checks("Haste","재빠름",{"Haste":"가속"})["terms"])
        self.assertFalse(p.quality_checks("Discovery +8%","발견 확률 +8%",{"Fake Discovery phrase":"발견 확률"})["terms"])
        self.assertTrue(p.quality_checks("Discovery +8%","아이템 희귀도 +8%")["terms"])
        self.assertEqual(p.chain_terms("Ore Discovery and Discovery +8%",{}),{"Ore Discovery":"광석발견","Discovery":"아이템 희귀도"})
        self.assertFalse(p.quality_checks("Sword Dance and Poison Bomb","검무와 독 폭탄")["terms"])
        self.assertTrue(p.quality_checks("Sword Dance and Poison Bomb","소드 댄스와 포이즌 밤")["terms"])
    def test_localized_release_date_and_approved_player_name(self):
        self.assertTrue(p.quality_checks("1.0 — December 1, 2026","1.0 — 2026년 12월 1일")["numbers"])
        self.assertFalse(p.quality_checks("1.0 — December 1, 2026","1.0 — 2026년 11월 1일")["numbers"])
        self.assertTrue(p.quality_checks("Ms008's Challenge","Ms008의 도전")["terms"])
        self.assertFalse(p.quality_checks("Ms008's Challenge","Ms009의 도전")["terms"])
    def test_colab_verifier_disconnect_preserves_completed_rows(self):
        rows=[{"id":str(i),"source":"Damage +2","context":"game","terms":{},"draft":"피해 +2","corrected":"피해량 +2","index_status":"COMPLETED","correction_status":"COMPLETED"} for i in (1,2)]
        with tempfile.TemporaryDirectory() as d:
            tmp=pathlib.Path(d)
            (tmp/"corrected.json").write_text(json.dumps(rows))
            (tmp/"bootstrap.json").write_text(json.dumps({k:"test" for k in ("RCLONE_DRIVE_ID","RCLONE_ZIP_SHA","MANIFEST_SHA","CACHE_SPEC")}))
            (tmp/"chain-prefetch-ready").touch()
            def invoke(args,limit,on_line,on_wait):
                marker=re.search(r"RO_LLM_[a-f0-9]{32}=", (tmp/"llm-remote.py").read_text()).group()
                on_line(marker+json.dumps({"id":"1","value":{"original":"ACCEPT","corrected":"ACCEPT"}}))
                return 124,"Connection was lost"
            real_load=p.load
            kernel=types.SimpleNamespace(invoke=invoke,report_failure=lambda *args:75,assignment_count=lambda:0)
            with patch.object(p,"load",side_effect=lambda name:kernel if name=="colab-kernel" else real_load(name)), patch.dict(os.environ,{"RO_REVIEW_SHARED_ROOT":"/tmp/test","RO_LIVE_AUDIT":"0","RO_AUDIT_REUSE_MODEL":"0"}):
                p.run(tmp,"test","verify")
            self.assertEqual(json.loads((tmp/"verified.json").read_text()),[{"id":"1","ko":"피해량 +2","status":"MODEL_VERIFIED"}])
            self.assertEqual(json.loads((tmp/"notification-counts.json").read_text())["total"],2)
    def test_idle_account_does_not_make_unknown_failure_retryable(self):
        kernel=p.load("colab-kernel")
        for raw in ("LLM_INPUT_IDS","MODEL_HASH_MISMATCH","REMOTE_REPORT_UNAVAILABLE","HTTP 403 Forbidden"):
            with self.subTest(raw=raw):
                self.assertEqual(kernel.report_failure("TEST",raw,lambda:0,lambda *a,**k:None),1)
        self.assertEqual(kernel.report_failure("TEST","Connection was lost",lambda:0,lambda *a,**k:None),75)

    def test_prefetch_only_allows_classified_transport_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            tmp=pathlib.Path(d)
            for name in ("Index-Translate-9B-Q6_K","Hy-MT3-7B-Q8_0","Qwen3-14B-Q4_K_M"):
                (tmp/("bootstrap-"+name+".json")).write_text(json.dumps({k:"test" for k in ("RCLONE_DRIVE_ID","RCLONE_ZIP_SHA","MANIFEST_SHA","CACHE_SPEC")}))
            real_load=p.load
            for code in (75,1):
                kernel=types.SimpleNamespace(invoke=lambda *a,**k:(124,"test failure"),report_failure=lambda *a:code,assignment_count=lambda:0)
                with patch.object(p,"load",side_effect=lambda name,*args:kernel if name=="kernel" else real_load(name,*args)),patch.dict(os.environ,{"RO_REVIEW_SHARED_ROOT":"/tmp/test","REMOTE_CONFIG":"/tmp/config","RO_LIVE_AUDIT":"0"}):
                    if code==75:self.assertEqual(p.prefetch(tmp,"test"),75)
                    else:
                        with self.assertRaises(RuntimeError):p.prefetch(tmp,"test")
                self.assertFalse((tmp/"chain-prefetch-ready").exists())
    def test_colab_index_transport_failure_can_continue_in_next_provider(self):
        rows=[{"id":"1","source":"Damage +2","context":"game","terms":{}}]
        with tempfile.TemporaryDirectory() as d:
            tmp=pathlib.Path(d)
            (tmp/"pending.json").write_text(json.dumps(rows))
            (tmp/"bootstrap.json").write_text(json.dumps({k:"test" for k in ("RCLONE_DRIVE_ID","RCLONE_ZIP_SHA","MANIFEST_SHA","CACHE_SPEC")}))
            (tmp/"chain-prefetch-ready").touch()
            kernel=types.SimpleNamespace(invoke=lambda *a,**k:(124,"Connection was lost"),report_failure=lambda *a:75,assignment_count=lambda:0)
            real_load=p.load
            with patch.object(p,"load",side_effect=lambda name:kernel if name=="colab-kernel" else real_load(name)),patch.dict(os.environ,{"RO_REVIEW_SHARED_ROOT":"/tmp/test","RO_LIVE_AUDIT":"0","RO_AUDIT_REUSE_MODEL":"0"}):
                with self.assertRaises(p.RecoverableInterruption):
                    p.run(tmp,"test","index")
            self.assertFalse((tmp/"verified.json").exists())

    def test_kaggle_checkpoint_survives_transport_failure(self):
        # External SDK and kernel are test adapters; exercise the real worker's
        # execute, report verification and atomic result file.
        names={"kagglesdk.kernels.types.kernels_api_service":("ApiGetKernelRequest","ApiCreateKernelSessionRequest","ApiCancelKernelSessionRequest"),
               "kagglesdk.common.types.operations_service":("GetOperationRequest",),
               "kaggle.api.kaggle_api_extended":("KaggleApi",)}
        modules={}
        for name,attrs in names.items():
            module=types.ModuleType(name)
            for attr in attrs:setattr(module,attr,object)
            modules[name]=module
        rows=[{"id":str(i),"source":"Damage +2","context":"game","terms":{}} for i in (1,2)]
        first={**rows[0],"draft":"피해 +2","corrected":"피해량 +2","index_status":"COMPLETED","correction_status":"COMPLETED","verdict":{"original":"ACCEPT","corrected":"ACCEPT"},"selection":{"id":"1","ko":"피해량 +2","status":"MODEL_VERIFIED"}}
        copies=[{"key":k,"bytes":10,"sha256":k} for k in ("index","correct","verify")]
        assets=[{"assets":[{"kind":"model","key":c["key"],"size":c["bytes"],"sha256":c["sha256"]} for c in copies]}]
        report={"kind":"production_translation","run_id":"123","input_count":2,"rows":[first],"copies":copies,
                "models":[{"gpu":0,"offloaded_layers":["1","1"]},{"gpu":1,"offloaded_layers":["1","1"]},{"gpu":"0+1","offloaded_layers":["1","1"],"split":"60,40","vram_by_gpu_mib":{"0":1,"1":1}}],
                "verified":1,"complete":False}
        failure="transport"
        class Kernel:
            def __init__(self,**kwargs):self.calls=0
            def start(self,**kwargs):pass
            def stop(self,**kwargs):pass
            def execute(self,code,**kwargs):
                self.calls+=1
                if self.calls==1:return {"status":"ok","outputs":[{"output_type":"stream","name":"stdout","text":"RO_CHECKPOINT="+json.dumps(report)}]}
                if failure=="transport":raise ConnectionError("test disconnect")
                if failure=="unexpected":raise RuntimeError("UNCLASSIFIED_KERNEL_ERROR")
                if failure=="malformed":return None
                return {"status":"error","outputs":[{"output_type":"error","ename":"AssertionError","evalue":"MODEL_HASH_MISMATCH"}]}
        modules["jupyter_kernel_client"]=types.SimpleNamespace(KernelClient=Kernel)
        handlers={s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
        try:
            with patch.dict(sys.modules,modules),tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{"RO_KAGGLE_LLM_DIR":d}):
                worker=p.load("kaggle-worker")
                worker.execute({"jupyterUrl":"https://example.invalid"},"pass",assets,rows,"123")
                self.assertEqual(json.loads((pathlib.Path(d)/"verified.json").read_text()),[first["selection"]])
                failure="integrity"
                with self.assertRaises(RuntimeError):
                    worker.execute({"jupyterUrl":"https://example.invalid"},"pass",assets,rows,"123")
                self.assertFalse((pathlib.Path(d)/"verified.json").exists())
                for failure in ("unexpected","malformed"):
                    with self.subTest(failure=failure):
                        with self.assertRaises((RuntimeError,AttributeError)):
                            worker.execute({"jupyterUrl":"https://example.invalid"},"pass",assets,rows,"123")
                        self.assertFalse((pathlib.Path(d)/"verified.json").exists())
                        self.assertFalse((pathlib.Path(d)/"notification-counts.json").exists())
        finally:
            for sig,handler in handlers.items():signal.signal(sig,handler)
if __name__=="__main__":unittest.main()
