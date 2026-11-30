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
      # The cleanup caller supplies a read-only GitHub token. If a run was
      # removed or cannot be verified, leave it for explicit cleanup.
      if ! gh api "repos/$GITHUB_REPOSITORY/actions/runs/$old" > "$tmp/run.json" 2>/dev/null; then continue; fi
      if python3 - "$tmp/run.json" <<'PY'
import datetime,json,sys
r=json.load(open(sys.argv[1]))
t=datetime.datetime.fromisoformat(r["updated_at"].replace("Z","+00:00"))
sys.exit(0 if r["status"]=="completed" and datetime.datetime.now(datetime.timezone.utc)-t>=datetime.timedelta(hours=24) else 1)
PY
      then remove_run "$old"; fi
    done < "$tmp/runs"
    ;;
  *) exit 2;;
esac
echo "Private transfer $op complete"
