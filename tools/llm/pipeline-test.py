import importlib.util,json,os,pathlib,re,tempfile,types,unittest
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
    def test_approved_term_required(self):
        self.assertFalse(p.quality_checks("Haste","재빠름",{"Haste":"가속"})["terms"])
        self.assertTrue(p.quality_checks("Haste","가속",{"Haste":"가속"})["terms"])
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
if __name__=="__main__":unittest.main()
