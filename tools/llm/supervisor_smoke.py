"""Synthetic-only live GPU coverage. No real game source or published records."""
import json
import pathlib
import sys
from collections import Counter

# Invented phrases, not captured game strings. IDs 22-25 are controlled faults.
SPECS = [
    ("Open the training chest.", "UI button", {}, []),
    ("Shadow Step", "skill name", {"Shadow Step":"쉐도우 스텝"}, []),
    ("Poison Bomb", "skill name", {"Poison Bomb":"포이즌 밤"}, []),
    ("Sword Dance", "skill name", {"Sword Dance":"소드 댄스"}, []),
    ("Zeny Rain", "skill name", {"Zeny Rain":"제니 레인"}, []),
    ("Demoralizing Shout", "skill name", {"Demoralizing Shout":"사기 저하의 함성"}, []),
    ("Retreat", "skill name", {"Retreat":"리트리트"}, []),
    ("Signature: Moon Lantern", "character creation", {"Signature":"대표 스킬"}, []),
    ("Discovery +7%", "stat modifier", {"Discovery":"아이템 희귀도"}, [{"source":"Discovery +4%","ko":"아이템 희귀도 +4%"}]),
    ("Deals 37% ATK damage to a single target.", "skill effect", {}, [{"source":"Deals 12% ATK damage to a single target.","ko":"단일 대상에게 12% ATK 피해를 줍니다."}]),
    ("Restores {amount} HP to the nearest ally.", "skill effect", {}, []),
    ("Reduces MATK by 13% for 4 seconds.", "debuff", {}, []),
    ("+3 s of stun", "duration modifier", {}, []),
    ("The shield lasts half as long against bosses.", "relative duration", {}, []),
    ("Does not trigger when SP is below 8%.", "negative condition", {}, []),
    ("Each hit has a 6% chance to restore 3 SP.", "probability", {}, []),
    ("Gain +2 STR and -3 AGI while moving.", "signed stats", {}, []),
    ("At most 4 marked enemies can be affected.", "target cap", {}, []),
    ("{player} obtained {item} at rank {rank}.", "loot notification", {}, []),
    ("The training gate opens after the second bell.", "wiki explanation", {}, []),
    ("Fixed an issue where the practice dummy ignored shields.", "synthetic patch note", {}, []),
    ("Deals 17% MATK damage to the nearest enemy.", "numeric repair", {}, []),
    ("Grants {amount} HP to {target} for 9 seconds.", "placeholder repair", {}, []),
    ("Increases ATK by 11% while the lantern is lit.", "review response repair", {}, []),
    ("Restores 29% HP when {target} is defeated.", "permanent integrity failure", {}, []),
]
FAULTS = {
    "22": ("initial", {"index":"가장 가까운 적에게 71% MATK 피해를 줍니다.",
                      "correct":"가장 가까운 적에게 72% MATK 피해를 줍니다."}),
    "23": ("initial", {"index":"대상에게 {amount} HP를 9초 동안 부여합니다.",
                      "correct":"{target}에게 HP를 9초 동안 부여합니다."}),
    "24": ("initial", {"verify":"invalid supervisor response (injected)"}),
    "25": ("always", {"index":"92% HP를 회복합니다.", "correct":"93% HP를 회복합니다."}),
}

def rows():
    return [{"id":str(i),"source":en,"context":context,"terms":terms,"examples":examples}
            for i,(en,context,terms,examples) in enumerate(SPECS,1)]

def write_plan(path):
    path.mkdir(parents=True,exist_ok=True)
    data=rows()
    (path/"pending.json").write_text(json.dumps([{k:v for k,v in r.items() if k!="examples"} for r in data],ensure_ascii=False))
    (path/"kaggle-hints.json").write_text(json.dumps({r["id"]:{"terms":r["terms"],"examples":r["examples"]} for r in data},ensure_ascii=False))

class FaultProbe:
    """Run actual model calls, then inject a known response fault in smoke only.
    Never replace a real Qwen repair decision with a fabricated one.
    """
    def __init__(self, actual, emit):
        self.actual=actual
        self.emit=emit
        self.ids={r["source"]:r["id"] for r in rows()}
        self.calls=Counter()
    def __call__(self,stage,payload):
        ident=self.ids[payload["source"]]
        self.calls[ident,stage]+=1
        value=self.actual(stage,payload)
        fault=FAULTS.get(ident)
        if fault and stage in fault[1] and (fault[0]=="always" or self.calls[ident,stage]==1):
            self.emit(smoke_injected=ident,model=stage,call=self.calls[ident,stage])
            return fault[1][stage]
        if payload.get("feedback") and stage in ("index","correct"):
            self.emit(smoke_repair=ident,model=stage,call=self.calls[ident,stage])
        return value

if __name__=="__main__":
    write_plan(pathlib.Path(sys.argv[1]))
