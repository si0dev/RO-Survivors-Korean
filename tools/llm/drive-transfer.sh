#!/usr/bin/env bash
# Run-scoped encrypted transfers on the existing personal Drive. Never upload
# source JSON or verified results to public GitHub Actions artifacts.
set -euo pipefail
umask 077
op="$1"; kind="${2:-}"; local_dir="${3:-}"; run="${4:-$GITHUB_RUN_ID}"
[[ "$run" =~ ^[0-9]+$ ]]
[[ "$GITHUB_REPOSITORY" == "si0dev/RO-Survivors-Korean" ]]
root="rocache:RO-Survivors-Korean-translation-tmp-v1"
remote="$root/$run"
manual_root="$root/manual-state"
if [[ "${RO_TRANSLATION_STATE_SMOKE:-0}" == 1 ]]; then
  [[ "$run" == "$GITHUB_RUN_ID" ]]
  manual_root="$remote/manual-state-smoke"
fi
tmp=$(mktemp -d "$RUNNER_TEMP/ro-drive-transfer.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
printf '%s\n' "$RCLONE_CONFIG_SECRET" > "$tmp/drive.conf"
unset RCLONE_CONFIG_SECRET
# Never write OAuth tokens or provider responses to the public CI log.
python3 - "$tmp/drive.conf" <<'PY'
import configparser,sys
c=configparser.ConfigParser(interpolation=None)
c.read(sys.argv[1])
assert c.sections()==["rocache"] and c["rocache"].get("type")=="drive" and c["rocache"].get("scope")=="drive.file","Unexpected Drive configuration"
PY
rc() {
  if ! timeout --kill-after=5s 90s rclone --config "$tmp/drive.conf" --retries 3 --low-level-retries 3 --drive-use-trash=false "$@" >"$tmp/stdout" 2>"$tmp/stderr"; then
    echo "Private transfer failed: $1" >&2
    return 1
  fi
}
remove_run() {
  local target="$1"
  rc mkdir "$root"
  rc lsf "$root" --dirs-only
  if grep -Fxq "$target/" "$tmp/stdout"; then
    rc purge "$root/$target"
  fi
  rc lsf "$root" --dirs-only
  ! grep -Fxq "$target/" "$tmp/stdout"
}
valid_task() {
  [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$ ]]
}
state_count() {
  local count=0 task status
  rc mkdir "$manual_root"
  rc lsf "$manual_root" --dirs-only
  cp "$tmp/stdout" "$tmp/tasks"
  while IFS= read -r task; do
    task="${task%/}"
    valid_task "$task" || continue
    # A successfully registered task always has its state file. An empty
    # directory left by an interrupted registration is not an active task.
    # Never infer absence from a failed provider call.
    if ! rc lsf "$manual_root/$task" --files-only; then
      count=$((count+1)); continue
    fi
    if ! grep -Fxq state.json "$tmp/stdout"; then
      rc purge "$manual_root/$task"
      continue
    fi
    if ! rc copyto "$manual_root/$task/state.json" "$tmp/state.json"; then
      count=$((count+1)); continue
    fi
    set +e
    python3 - "$tmp/state.json" "$task" <<'PY'
import datetime,json,sys
try:
    state=json.load(open(sys.argv[1]))
    assert state["task"]==sys.argv[2]
    expires=datetime.datetime.fromisoformat(state["expires_at"].replace("Z","+00:00"))
    raise SystemExit(0 if expires<=datetime.datetime.now(datetime.timezone.utc) else 1)
except Exception:
    raise SystemExit(2)
PY
    status=$?
    set -e
    if [[ "$status" == 0 ]]; then
      rc purge "$manual_root/$task"
    elif [[ "$status" == 2 ]] && rc lsjson "$manual_root/$task/state.json" --stat && python3 - "$tmp/stdout" <<'PY'
import datetime,json,sys
try:
    state=json.load(open(sys.argv[1]))
    modified=datetime.datetime.fromisoformat(state["ModTime"].replace("Z","+00:00"))
    sys.exit(0 if datetime.datetime.now(datetime.timezone.utc)-modified>=datetime.timedelta(hours=24) else 1)
except Exception:
    sys.exit(1)
PY
    then
      # A corrupt record is fail-closed until its provider timestamp expires.
      rc purge "$manual_root/$task"
    else
      count=$((count+1))
    fi
  done < "$tmp/tasks"
  printf '%s\n' "$count"
}
case "$op" in
  put|get)
    case "$kind" in
      input) file=update-plan.enc;;
      result) file=update-result.enc;;
      audit) file=manifest.json;;
      *) exit 2;;
    esac
    [[ -n "$local_dir" ]]
    if [[ "$op" == put ]]; then
      test -s "$local_dir/$file"
      if [[ "$kind" == audit ]]; then
        # Audit input is a manifest of hashes/counts plus encrypted batches.
        for path in "$local_dir"/*; do
          [[ "$(basename "$path")" =~ ^(manifest\.json|batch-[0-9]{4}\.enc)$ ]] || exit 2
        done
        rc copy "$local_dir" "$remote/$kind"
        rc check "$local_dir" "$remote/$kind" --download --one-way
      else
        if [[ "$kind" == result ]]; then
          # Record recovery eligibility before uploading results. Discovery
          # still requires both files and a completed GitHub run.
          mkdir -p "$tmp/deferred"
          printf '%s\n' finalization > "$tmp/deferred/finalization"
          rc copyto "$tmp/deferred/finalization" "$remote/deferred/finalization"
        fi
        rc copyto "$local_dir/$file" "$remote/$kind/$file"
        rc copyto "$remote/$kind/$file" "$tmp/roundtrip"
        cmp -s "$local_dir/$file" "$tmp/roundtrip"
      fi
    else
      mkdir -p "$local_dir"
      if [[ "$kind" == audit ]]; then rc copy "$remote/$kind" "$local_dir"
      else rc copyto "$remote/$kind/$file" "$local_dir/$file"; fi
      test -s "$local_dir/$file"
    fi
    ;;
  delete) remove_run "$run";;
  state-start)
    valid_task "$kind"
    rc mkdir "$manual_root/$kind"
    python3 - "$tmp/state.json" "$kind" "$run" "${GITHUB_ACTOR:-unknown}" "${RO_TRANSLATION_STATE_SMOKE:-0}" "${RO_TRANSLATION_STATE_EXPIRE_SMOKE:-0}" <<'PY'
import datetime,json,sys
now=datetime.datetime.now(datetime.timezone.utc)
expires=now+datetime.timedelta(hours=24)
if sys.argv[6]=="1":
    assert sys.argv[5]=="1","Expiry fixture is restricted to isolated smoke state"
    expires=now-datetime.timedelta(seconds=1)
json.dump({"schema":1,"task":sys.argv[2],"run":sys.argv[3],"actor":sys.argv[4],"updated_at":now.isoformat().replace("+00:00","Z"),"expires_at":expires.isoformat().replace("+00:00","Z")},open(sys.argv[1],"w"),separators=(",",":"))
PY
    rc copyto "$tmp/state.json" "$manual_root/$kind/state.json"
    ;;
  state-orphan-smoke)
    [[ "${RO_TRANSLATION_STATE_SMOKE:-0}" == 1 ]]
    valid_task "$kind"
    rc mkdir "$manual_root/$kind"
    ;;
  state-finish)
    valid_task "$kind"
    rc mkdir "$manual_root"
    rc lsf "$manual_root" --dirs-only
    if grep -Fxq "$kind/" "$tmp/stdout"; then rc purge "$manual_root/$kind"; fi
    ;;
  state-count) state_count;;
  find-deferred|list-retained)
    rc mkdir "$root"
    rc lsf "$root" --dirs-only
    cp "$tmp/stdout" "$tmp/runs"
    found=""
    while IFS= read -r candidate; do
      candidate="${candidate%/}"
      [[ "$candidate" =~ ^[0-9]+$ && "$candidate" != "$GITHUB_RUN_ID" ]] || continue
      rc lsf "$root/$candidate" --recursive --files-only
      if grep -Fxq 'deferred/finalization' "$tmp/stdout" && grep -Fxq 'input/update-plan.enc' "$tmp/stdout" && grep -Fxq 'result/update-result.enc' "$tmp/stdout"; then
        if gh api "repos/$GITHUB_REPOSITORY/actions/runs/$candidate" > "$tmp/run.json" 2>/dev/null && python3 - "$tmp/run.json" "$op" "$GITHUB_REPOSITORY" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
statuses=("completed","in_progress") if sys.argv[2]=="list-retained" else ("completed",)
sys.exit(0 if r.get("status") in statuses and r.get("path")==".github/workflows/auto-translate.yml" and r.get("head_branch")=="main" and (r.get("head_repository") or {}).get("full_name")==sys.argv[3] else 1)
PY
        then
          if [[ "$op" == list-retained ]]; then
            sha=$(jq -er '.head_sha' "$tmp/run.json")
            [[ "$sha" =~ ^[0-9a-f]{40}$ ]]
            printf '%s\t%s\n' "$candidate" "$sha"
            continue
          fi
          prs=$(gh pr list --state all --head "automation/translation-update-$candidate" --json state --jq '.[].state')
          if grep -Fxq MERGED <<< "$prs"; then
            remove_run "$candidate"
            continue
          fi
          if grep -Fxq OPEN <<< "$prs"; then continue; fi
          found="$candidate"
          break
        fi
      fi
    done < <(sort -n "$tmp/runs")
    if [[ "$op" == find-deferred ]]; then printf '%s\n' "$found"; fi
    ;;
  keep-if-complete)
    rc mkdir "$root"
    rc lsf "$root" --dirs-only
    if grep -Fxq "$run/" "$tmp/stdout"; then
      rc lsf "$remote" --recursive --files-only
      if grep -Fxq 'input/update-plan.enc' "$tmp/stdout" && grep -Fxq 'result/update-result.enc' "$tmp/stdout"; then
        echo "Verified encrypted recovery data retained privately"
      else
        remove_run "$run"
      fi
    fi
    ;;
  prune)
    rc mkdir "$root"
    rc lsjson "$root" --dirs-only
    cp "$tmp/stdout" "$tmp/dirs.json"
    # Do not infer age from mutable folder modification times. Only purge
    # runs confirmed completed at least 24 hours ago by GitHub.
    python3 - "$tmp/dirs.json" <<'PY' > "$tmp/runs"
import json,re,sys
for item in json.load(open(sys.argv[1])):
    name=item["Name"]
    if re.fullmatch(r"[0-9]+",name): print(name)
PY
    while IFS= read -r old; do
      [[ "$old" != "$GITHUB_RUN_ID" ]] || continue
      # A deleted run may leave encrypted transfers behind. Only an explicit,
      # repeated 404 under a working repository credential can establish absence.
      endpoint="repos/$GITHUB_REPOSITORY/actions/runs/$old"
      if ! gh api "$endpoint" > "$tmp/run.json" 2>"$tmp/gh-error"; then
        grep -Eq '\(HTTP 404\)
      rc lsf "$root/$old" --recursive --files-only
      threshold=24
      if grep -Fxq 'deferred/finalization' "$tmp/stdout"; then threshold=168; fi
      if python3 - "$tmp/run.json" "$threshold" <<'PY'
import datetime,json,sys
r=json.load(open(sys.argv[1]))
t=datetime.datetime.fromisoformat(r["updated_at"].replace("Z","+00:00"))
sys.exit(0 if r["status"]=="completed" and datetime.datetime.now(datetime.timezone.utc)-t>=datetime.timedelta(hours=int(sys.argv[2])) else 1)
PY
      then remove_run "$old"; fi
    done < "$tmp/runs"
    ;;
  *) exit 2;;
esac
if [[ "$op" != state-count && "$op" != find-deferred && "$op" != list-retained ]]; then
  echo "Private transfer $op complete"
fi
 "$tmp/gh-error" || continue
        gh api "repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID" > "$tmp/current-run.json" 2>/dev/null || continue
        if ! python3 - "$tmp/current-run.json" "$GITHUB_REPOSITORY" "$GITHUB_RUN_ID" <<'PY'
import json,sys
r=json.load(open(sys.argv[1]))
sys.exit(0 if str(r.get("id"))==sys.argv[3] and r.get("repository",{}).get("full_name")==sys.argv[2] else 1)
PY
        then continue; fi
        # Use file timestamps, never mutable folder timestamps. An orphan gets
        # the longest retention window; leave unknown files untouched.
        if ! rc lsjson "$root/$old" --recursive --files-only; then continue; fi
        if ! python3 - "$tmp/stdout" <<'PY'
import datetime,json,re,sys
try:
    cutoff=datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(days=7)
    files=json.load(open(sys.argv[1]))
    allowed=r"(?:input/update-plan\.enc|result/update-result\.enc|deferred/finalization|audit/manifest\.json|audit/batch-[0-9]{4}\.enc)"
    assert isinstance(files,list)
    for item in files:
        assert not item.get("IsDir") and re.fullmatch(allowed,item["Path"])
        modified=datetime.datetime.fromisoformat(item["ModTime"].replace("Z","+00:00"))
        assert modified<=cutoff
except Exception:
    sys.exit(1)
PY
        then continue; fi
        if gh api "$endpoint" > "$tmp/run.json" 2>"$tmp/gh-error"; then continue; fi
        grep -Eq '\(HTTP 404\)
      rc lsf "$root/$old" --recursive --files-only
      threshold=24
      if grep -Fxq 'deferred/finalization' "$tmp/stdout"; then threshold=168; fi
      if python3 - "$tmp/run.json" "$threshold" <<'PY'
import datetime,json,sys
r=json.load(open(sys.argv[1]))
t=datetime.datetime.fromisoformat(r["updated_at"].replace("Z","+00:00"))
sys.exit(0 if r["status"]=="completed" and datetime.datetime.now(datetime.timezone.utc)-t>=datetime.timedelta(hours=int(sys.argv[2])) else 1)
PY
      then remove_run "$old"; fi
    done < "$tmp/runs"
    ;;
  *) exit 2;;
esac
if [[ "$op" != state-count && "$op" != find-deferred && "$op" != list-retained ]]; then
  echo "Private transfer $op complete"
fi
 "$tmp/gh-error" || continue
        remove_run "$old"
        echo "Expired orphaned private transfer removed"
        continue
      fi
      rc lsf "$root/$old" --recursive --files-only
      threshold=24
      if grep -Fxq 'deferred/finalization' "$tmp/stdout"; then threshold=168; fi
      if python3 - "$tmp/run.json" "$threshold" <<'PY'
import datetime,json,sys
r=json.load(open(sys.argv[1]))
t=datetime.datetime.fromisoformat(r["updated_at"].replace("Z","+00:00"))
sys.exit(0 if r["status"]=="completed" and datetime.datetime.now(datetime.timezone.utc)-t>=datetime.timedelta(hours=int(sys.argv[2])) else 1)
PY
      then remove_run "$old"; fi
    done < "$tmp/runs"
    ;;
  *) exit 2;;
esac
if [[ "$op" != state-count && "$op" != find-deferred && "$op" != list-retained ]]; then
  echo "Private transfer $op complete"
fi
