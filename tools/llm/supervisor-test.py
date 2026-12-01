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
        self.assertEqual(len(waves),3)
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
    def test_invalid_review_with_numeric_errors_routes_to_translator(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            if stage=="verify":
                return decision("accept","index") if p["feedback"] else "invalid"
            if p["feedback"]:
                self.assertEqual(stage,"index")
                self.assertEqual(p["feedback"]["reason"],"integrity")
                self.assertIn("10%",p["feedback"]["instruction"])
                return "10% ATK 피해를 줍니다."
            return "20% ATK 피해를 줍니다."
        waves=list(supervisor.rounds([row(1)],call))
        self.assertEqual(calls,["index","correct","verify","index","verify"])
        self.assertEqual(waves[0]["retry"],1)
        self.assertEqual(waves[1]["new"][0]["status"],"MODEL_VERIFIED")

    def test_invalid_review_with_one_valid_candidate_only_retries_review(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            if stage=="verify":
                return decision("accept","correct") if p["feedback"] else "invalid"
            return "10% ATK 피해를 줍니다." if stage=="correct" else "20% ATK 피해를 줍니다."
        waves=list(supervisor.rounds([row(1)],call))
        self.assertEqual(calls,["index","correct","verify","verify"])
        self.assertEqual(len(waves[-1]["new"]),1)

    def test_repeat_invalid_review_tries_other_translator_but_never_approves(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            if stage=="verify":
                return "invalid"
            return "20% ATK 피해를 줍니다."
        waves=list(supervisor.rounds([row(1)],call))
        self.assertEqual(calls[:7],["index","correct","verify","index","verify","correct","verify"])
        self.assertLessEqual(len(waves),4)
        self.assertFalse(any(w["new"] for w in waves))
        self.assertEqual(waves[-1]["selected"][0]["status"],"REVIEW_REQUIRED")

    def test_explicit_verify_retry_with_placeholder_errors(self):
        def call(stage,p):
            if stage=="verify":
                return decision("accept","index") if p["feedback"] else decision("retry","verify","response","Review again.")
            if p["feedback"]:
                self.assertIn("{amount}",p["feedback"]["instruction"])
                return "{amount} HP를 회복합니다."
            return "HP를 회복합니다."
        waves=list(supervisor.rounds([row(1,"Restores {amount} HP.")],call))
        self.assertEqual(waves[0]["retry"],1)
        self.assertEqual(len(waves[-1]["new"]),1)

    def test_repeated_valid_repair_instruction_switches_translator(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            if stage=="verify":
                if p["candidates"]["index"]=="{amount} HP를 회복합니다.":
                    return decision("accept","index")
                return decision("retry","correct","omission","Restore the missing variable.")
            if stage=="index" and p["feedback"]:
                self.assertEqual(p["feedback"]["model"],"index")
                self.assertIn("{amount}",p["feedback"]["instruction"])
                return "{amount} HP를 회복합니다."
            return "HP를 회복합니다."
        waves=list(supervisor.rounds([row(1,"Restores {amount} HP.")],call))
        self.assertEqual(calls,["index","correct","verify","correct","verify","index","verify"])
        self.assertEqual(waves[-1]["new"][0]["status"],"MODEL_VERIFIED")

    def test_changed_reason_does_not_repeat_unchanged_translation(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            if stage=="verify":
                reason="omission" if not p["feedback"] else "meaning"
                return decision("retry","correct",reason,"Repair the missing meaning.")
            return "HP를 회복합니다."
        waves=list(supervisor.rounds([row(1,"Restores {amount} HP.")],call))
        self.assertEqual(calls,["index","correct","verify","correct","verify","index","verify"])
        self.assertEqual(waves[-1]["retry"],0)
        self.assertFalse(any(w["new"] for w in waves))

    def test_semantic_hold_is_not_overridden(self):
        calls=[]
        def call(stage,p):
            calls.append(stage)
            return decision("hold","none","uncertain") if stage=="verify" else "20% ATK 피해를 줍니다."
        waves=list(supervisor.rounds([row(1)],call))
        self.assertEqual(calls,["index","correct","verify"])
        self.assertFalse(waves[0]["new"])

    def test_review_schema_only_allows_objectively_valid_approval(self):
        branches=supervisor.decision_schema({"index":{"numbers":False},"correct":{"numbers":True}})["anyOf"]
        accept=next(b for b in branches if b["properties"]["action"]["enum"]==["accept"])
        self.assertEqual(accept["properties"]["model"]["enum"],["correct"])
        self.assertEqual(accept["properties"]["reason"]["enum"],["none"])
        self.assertFalse(accept["additionalProperties"])
        invalid=supervisor.decision_schema({"index":{"numbers":False},"correct":{"numbers":False}})["anyOf"]
        self.assertFalse(any(b["properties"]["action"]["enum"]==["accept"] for b in invalid))

    def test_live_review_request_uses_schema_and_rejects_truncation(self):
        from unittest.mock import patch,Mock
        response=Mock(status_code=200)
        approved=decision("accept","correct")
        response.json.return_value={"choices":[{"finish_reason":"stop","message":{"content":approved}}]}
        payload={"source":"Deals 10% ATK damage.","context":"synthetic","terms":{},
                 "candidates":{"index":"20% ATK 피해","correct":"10% ATK 피해"},
                 "checks":{"index":{"numbers":False},"correct":{"numbers":True}}}
        with patch.object(supervisor.requests,"post",return_value=response) as post:
            self.assertEqual(supervisor.model_call("verify",payload,{"verify":"http://localhost"}),approved)
            request=post.call_args.kwargs["json"]
            self.assertEqual(request["response_format"]["type"],"json_object")
            self.assertEqual(request["response_format"]["schema"],supervisor.decision_schema(payload["checks"]))
            response.json.return_value["choices"][0]["finish_reason"]="length"
            with self.assertRaises(ValueError):
                supervisor.model_call("verify",payload,{"verify":"http://localhost"})
            response.status_code=400
            with self.assertRaises(ValueError):
                supervisor.model_call("verify",payload,{"verify":"http://localhost"})

    def test_empty_and_retry_limit(self):
        self.assertEqual(list(supervisor.rounds([],lambda *args: self.fail()))[0]["selected"],[])
        with self.assertRaises(ValueError):list(supervisor.rounds([row(1)],lambda *args:None,max_retries=4))

if __name__=="__main__":unittest.main()
