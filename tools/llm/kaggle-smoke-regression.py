"""Offline regression tests for the narrowly scoped numeric exceptions."""
import importlib.util,pathlib,sys,types
from unittest.mock import patch
root=pathlib.Path(__file__).resolve().parent
def load(name):
    spec=importlib.util.spec_from_file_location(name,root/(name+".py"))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
t=load("colab-translate")
p=load("pipeline")
r=load("colab-review")
good=[
    ("Gain 1 Zeny every second.","1초마다 1 제니를 획득합니다."),
    ("For each defeated enemy, gain 1 EXP.","적을 1명 처치할 때마다 EXP 1을 획득합니다."),
    ("For each defeated enemy, gain 10 EXP.","적을 1마리 처치할 때마다 10 EXP를 획득합니다."),
    ("For each defeated enemy, gain 12 EXP.","적을 1명 처치할 때마다 12 EXP를 획득합니다."),
    ("Increases Discovery by 8%.","아이템 희귀도 8% 증가."),
    ("+10 s of poison","중독 지속 시간 +10초"),
]
bad=[
    ("Gain 1 Zeny every second.","2초마다 1 제니를 획득합니다."),
    ("Gain 1 Zeny every second.","1초마다 2 제니를 획득합니다."),
    ("Gain 5 Zeny every second.","1초마다 6 제니를 획득합니다."),
    ("Gain 5 Zeny every second.","1초마다 5 제니와 1 HP를 획득합니다."),
    ("For each defeated enemy, gain 10 EXP.","적을 2마리 처치할 때마다 10 EXP를 획득합니다."),
    ("For each defeated enemy, gain 10 EXP.","적을 1마리 처치할 때마다 11 EXP를 획득합니다."),
    ("For each defeated enemy, gain 10 EXP.","적을 1마리 처치할 때마다 10 EXP와 1 제니를 획득합니다."),
    ("Gain 5 Zeny.","1초마다 5 제니를 획득합니다."),
    ("Increases Discovery by 8%.","아이템 희귀도 9% 증가."),
    ("Increases Discovery by 8%.","아이템 희귀도 8 증가."),
    ("+10 s of poison","중독 지속 시간 -10초"),
    ("+10 s of poison","+10초 동안 중독됩니다."),
    ("Deals {damage} damage to nearby enemies.","주변 적에게 {amount} 피해를 줍니다."),
]
for source,ko in good:
    checks=p.quality_checks(source,ko,{})
    assert all(checks.values()),(source,ko,checks)
for source,ko in bad:
    checks=p.quality_checks(source,ko,{})
    assert not all(checks.values()),(source,ko,checks)
# Confirm the prompt receives approved terms and scoped duration guidance.
class Response:
    status_code=200
    def json(self):return {"choices":[{"message":{"content":"ACCEPT"},"finish_reason":"stop"}]}
for source,ko in (good[-2],good[-1],good[0]):
    with patch("requests.post",return_value=Response()) as post:
        assert r.review_one({"source":source,"candidate":ko,"terms":t.required_terms(source)}, "http://localhost")=="ACCEPT"
        prompt=post.call_args.kwargs["json"]["messages"][0]["content"]
        assert ("Discovery 是本游戏" in prompt)==("Discovery" in source)
        assert ("此原文为有符号" in prompt)==source.startswith("+")
print("KAGGLE_VALIDATION_REGRESSION_OK positive=6 negative=13 prompt=3")
