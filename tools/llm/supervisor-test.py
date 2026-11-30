import unittest
import supervisor

def row(i, source="Deals 10% ATK damage."):
    return {"id":str(i),"source":source,"context":"synthetic skill","terms":{},"examples":[]}

def decision(action,model,reason="none",instruction=""):
    import json
    return json.dumps(dict(action=action,model=model,reason=reason,instruction=instruction))

class SupervisorTest(unittest.TestCase):
    def test_handoff_before_retry_and_no_reprocessing(self):
        events=[]
        def call(stage,p):
            i=p["source"]
            events.append((stage,i))
            if stage=="verify":
                if i.startswith("Deals") or p["feedback"]:
                    return decision("accept","correct")
                return decision("retry","correct","fluency","Repair the Korean wording.")
            if p["feedback"]:
                self.assertEqual(stage,"correct")
                self.assertEqual(p["feedback"]["reason"],"fluency")
                self.assertTrue(p["candidates"]["index"])
            return "10% ATK 피해를 줍니다." if i.startswith("Deals") else "체력을 회복합니다."
        it=supervisor.rounds([row(1),row(2,"Restores health.")],call)
        first=next(it)
        self.assertEqual([r["id"] for r in first["new"]],["1"])
        self.assertEqual(len(events),6)
        second=next(it)
        self.assertEqual([r["id"] for r in second["new"]],["2"])
        self.assertEqual([s for s,i in events if i.startswith("Deals")],["index","correct","verify"])
        self.assertEqual(second["retry"],0)
        with self.assertRaises(StopIteration):next(it)
    def test_numeric_guard_and_repeat_stop(self):
        def call(stage,p):
            if stage=="verify":return decision("accept","index")
            return "20% ATK 피해를 줍니다."
        waves=list(supervisor.rounds([row(1)],call))
        self.assertEqual(len(waves),2)
        self.assertFalse(any(w["new"] for w in waves))
        self.assertEqual(waves[-1]["selected"][0]["status"],"REVIEW_REQUIRED")
    def test_placeholders_terms_and_schema(self):
        r=row(1,"Discovery +10% {value}")
        r["terms"]={"Discovery":"아이템 희귀도"}
        def call(stage,p):
            self.assertEqual(p["terms"]["Discovery"],"아이템 희귀도")
            if stage=="verify":return decision("accept","index")
            return "발견 확률 +10% {wrong}"
        self.assertFalse(any(w["new"] for w in supervisor.rounds([r],call)))
        for invalid in ('{"action":"shell"}','[]',decision("accept","shell")):
            with self.assertRaises((ValueError,TypeError)):supervisor.checked_decision(invalid,{"index":"번역"})
    def test_malformed_supervisor_retries_only_supervisor(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            if stage!="verify":return "10% ATK 피해를 줍니다."
            return decision("accept","index") if p["feedback"] else "invalid"
        waves=list(supervisor.rounds([row(1)],call))
        self.assertEqual(calls,["index","correct","verify","verify"])
        self.assertEqual(len(waves[-1]["new"]),1)
    def test_empty_and_retry_limit(self):
        self.assertEqual(list(supervisor.rounds([],lambda *args: self.fail()))[0]["selected"],[])
        with self.assertRaises(ValueError):list(supervisor.rounds([row(1)],lambda *args:None,max_retries=4))

if __name__=="__main__":unittest.main()
