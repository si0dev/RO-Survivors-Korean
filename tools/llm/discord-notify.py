#!/usr/bin/env python3
"""Send only aggregate status from trusted GitHub runners; never log the webhook."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# Discord requires the numeric user ID rather than the account name.
ADMIN_USER_ID = "943452713973338135"


def send(title, detail, *, mention_admin=False):
    url = os.environ.get("DISCORD_WEBHOOK_URL", "")
    if not url:
        print("Discord notification skipped: webhook not configured.")
        return False
    if not re.fullmatch(r"https://(?:discord\.com|discordapp\.com)/api/webhooks/[0-9]+/[A-Za-z0-9_.-]+", url):
        print("::warning::Discord webhook format invalid.")
        return False
    run = os.environ["GITHUB_RUN_ID"]
    repo = os.environ["GITHUB_REPOSITORY"]
    attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    link = f"https://github.com/{repo}/actions/runs/{run}"
    data = {"content": f"**RO Survivors 한국어 패치 | {title}**\n{detail}\n[CI 실행 보고서]({link}) · 시도 {attempt}", "allowed_mentions": {"parse": []}}
    if mention_admin:
        data["content"] = f"<@{ADMIN_USER_ID}>\n" + data["content"]
        data["allowed_mentions"]["users"] = [ADMIN_USER_ID]
    req = urllib.request.Request(url + "?wait=true", data=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": "RO-Survivors-Korean-CI"}, method="POST")
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=12) as response:
            if response.status not in (200, 204):
                return False
        print("DISCORD_NOTIFICATION_DELIVERED")
        return True
    except (OSError, ValueError):
        print("::warning::Discord notification failed (details suppressed).")
        return False


def read(path):
    return json.loads(Path(path).read_text())


def main():
    stage, *args = sys.argv[1:]
    if stage == "inventory":
        plan = read(args[0])
        new = sum(row["record"]["baseline"] is None for row in plan["rows"])
        changed = len(plan["rows"]) - new
        if plan.get("publishedBuild") and plan.get("build") != plan["publishedBuild"]:
            delivered=send("게임 업데이트 감지", f"신규 {new}개 / 원문 변경 {changed}개\n기존 번역 재사용 {len(plan['reused'])}개 / 모델 검수 대상 {len(plan['pending'])}개 / 보류 {len(plan['deferred'])}개")
            if delivered and os.environ.get("GITHUB_OUTPUT"):
                with open(os.environ["GITHUB_OUTPUT"],"a") as output: output.write("delivered=true\n")
    elif stage == "review":
        counts = read(args[0])
        original, recovered, verified, total = (counts[k] for k in ("original", "recovered", "verified", "total"))
        if not all(type(n) is int and n >= 0 for n in (original, recovered, verified, total)) or original + recovered != verified or verified > total:
            raise ValueError("invalid review counts")
        print(f"MODEL_REVIEW_COUNTS={original},{recovered},{verified},{total}")
    elif stage == "candidate":
        count, pr = args
        if int(count) > 0 and re.fullmatch(r"https://github\.com/si0dev/RO-Survivors-Korean/pull/[0-9]+", pr):
            send("번역 반영 후보 생성", f"반영 후보 {int(count)}개 · 검토 대기\n[번역 PR]({pr})")
    elif stage == "manual-review":
        count=int(args[0])
        if count>0:send("자동 번역 수동 검토 필요",f"동일 원문 품질 검증 한도에 도달한 항목 {count}개. 기존 번역 및 배포는 유지됩니다.", mention_admin=True)
    elif stage == "failure":
        send("자동 번역: 관리자 개입 필요", "자동 복구가 완료되지 않았습니다. 실패 단계: " + ", ".join(args), mention_admin=True)
    elif stage == "publication":
        partial=len(args)>0 and args[0]=="true"
        recovered=len(args)>1 and args[1]=="true"
        title="한국어 번역 부분 배포 완료" if partial else "한국어 번역 정식 배포 완료"
        detail="검증된 번역 데이터가 배포 브랜치에 반영되었습니다."
        if recovered:detail+=" 이전 실패 작업의 검증 결과 복구가 완료되었습니다."
        send(title,detail)
    elif stage == "test":
        return 0 if send("웹훅 연결 테스트", "실제 자동화가 아닌 연결 확인 메시지입니다.", mention_admin=True) else 1
    else:
        raise ValueError("invalid notification stage")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print("::warning::Discord notification could not be prepared (details suppressed).")
        sys.exit(1)
