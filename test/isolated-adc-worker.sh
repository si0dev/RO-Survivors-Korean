#!/usr/bin/env bash
set -euo pipefail
export RUNNER_TEMP=$(mktemp -d)
trap 'rm -rf "$RUNNER_TEMP"' EXIT
export GITHUB_RUN_ID=42 GITHUB_REPOSITORY=test/repo AUDIT_SEAL_SECRET=mock
export GITHUB_OUTPUT="$RUNNER_TEMP/outputs"
source tools/llm/workflow.sh
mkdir -p "$tmp"
select_colab_adc() { test "$1" = COLAB_ADC_JSON; printf '%s\n' "$1" >> "$tmp/tried"; }
allocate_gpu() { printf '%s\n' "503 Service Unavailable" > "$tmp/gpu-session.log"; return 1; }
check() { return 0; }
python() { if [ "$1" = tools/llm/session-check.py ]; then test "$2" = POST; else command python "$@"; fi; }
export COLAB_ADC_JSON=mock1
allocate_single_adc 2
test "$(cat "$GITHUB_OUTPUT")" = availability=retry
test "$(awk 'END{print NR}' "$tmp/tried")" = 1
test ! -e "$tmp/comparison-session"
: > "$GITHUB_OUTPUT"
export COLAB_ADC_JSON=mock2
allocate_gpu() { return 0; }
allocate_single_adc 3
test "$(cat "$GITHUB_OUTPUT")" = availability=allocated
test "$(cat "$tmp/comparison-session")" = ro-translate-42-3
mkdir -p "$RUNNER_TEMP/plan"
printf '%s\n' '{"build":"test","rows":[],"pending":[]}' > "$RUNNER_TEMP/plan/plan.json"
node tools/llm/update-transfer.mjs pack-plan "$RUNNER_TEMP/plan" "$RUNNER_TEMP/sealed"
node tools/llm/update-transfer.mjs unpack-plan "$RUNNER_TEMP/sealed" "$RUNNER_TEMP/restored" "$RUNNER_TEMP/llm"
node -e 'const assert=require("node:assert/strict");assert.deepEqual(require(process.env.RUNNER_TEMP+"/restored/plan.json"),require(process.env.RUNNER_TEMP+"/plan/plan.json"))'
echo "ISOLATED_ADC_WORKER_TESTS_PASS"



# A lost runtime can already be gone by the time stop is called. The
# authenticated post-check, not the stop exit code, establishes cleanup.
(
  mkdir -p "$tmp"
  touch "$GOOGLE_APPLICATION_CREDENTIALS"
  printf '%s\n' ro-translate-42-3 > "$tmp/comparison-session"
  check() { test "$1" = stop-session; return 1; }
  python() { test "$1" = tools/llm/session-check.py && test "$2" = POST; }
  cleanup
  test ! -e "$tmp"
)
(
  mkdir -p "$tmp"
  touch "$GOOGLE_APPLICATION_CREDENTIALS"
  printf '%s\n' ro-translate-42-3 > "$tmp/comparison-session"
  check() { return 0; }
  python() { return 1; }
  if cleanup; then exit 1; fi
  test ! -e "$tmp"
)
echo "COLAB_CLEANUP_RECONCILIATION_PASS"

# Exercise the actual private-transfer retention command against fake external
# providers. A missing GitHub run is not the same as a failed API request.
(
  export GITHUB_REPOSITORY=si0dev/RO-Survivors-Korean
  export RCLONE_CONFIG_SECRET=$'[rocache]\ntype=drive\nscope=drive.file'
  export TEST_DRIVE="$RUNNER_TEMP/fixture-drive"
  mkdir -p "$TEST_DRIVE" "$RUNNER_TEMP/bin"
  for id in 11 12 13 14 15 16 17 42; do mkdir -p "$TEST_DRIVE/$id"; done
  cat > "$RUNNER_TEMP/bin/gh" <<'SH'
#!/usr/bin/env bash
id="${!#}"; id="${id##*/}"
case "$id" in
  42) printf '{"id":42,"repository":{"full_name":"si0dev/RO-Survivors-Korean"},"status":"in_progress"}\n' ;;
  11|12|14) echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
  13) echo 'gh: Forbidden (HTTP 403)' >&2; exit 1 ;;
  15) printf '{"id":15,"status":"in_progress","updated_at":"2020-01-01T00:00:00Z"}\n' ;;
  16) printf '{"id":16,"status":"completed","updated_at":"2020-01-01T00:00:00Z"}\n' ;;
  17) echo 'gh: Service Unavailable (HTTP 503)' >&2; exit 1 ;;
  *) exit 1 ;;
esac
SH
  cat > "$RUNNER_TEMP/bin/rclone" <<'PY'
#!/usr/bin/env python3
import datetime,json,os,pathlib,shutil,sys
args=sys.argv[1:]; cmd=args[args.index("--drive-use-trash=false")+1]; rest=args[args.index(cmd)+1:]
root=pathlib.Path(os.environ["TEST_DRIVE"])
path=rest[0].split("rocache:RO-Survivors-Korean-translation-tmp-v1",1)[1].strip("/")
d=root/path
if cmd=="mkdir":d.mkdir(parents=True,exist_ok=True)
elif cmd=="lsf":
    if "--dirs-only" in rest:
        for f in d.iterdir():
            if f.is_dir():print(f.name+"/")
    elif "--files-only" in rest:print("input/update-plan.enc")
elif cmd=="lsjson":
    if "--dirs-only" in rest:print(json.dumps([{"Name":f.name} for f in d.iterdir() if f.is_dir()]))
    else:
        stamp=datetime.datetime.now(datetime.timezone.utc).isoformat() if path=="12" else "2020-01-01T00:00:00Z"
        name="unrelated.txt" if path=="14" else "input/update-plan.enc"
        print(json.dumps([{"Path":name,"ModTime":stamp,"IsDir":False}]))
elif cmd=="purge":shutil.rmtree(d)
else:sys.exit(2)
PY
  chmod +x "$RUNNER_TEMP/bin/"{gh,rclone}
  export PATH="$RUNNER_TEMP/bin:$PATH"
  bash tools/llm/drive-transfer.sh prune
  test ! -d "$TEST_DRIVE/11"
  test ! -d "$TEST_DRIVE/16"
  for id in 12 13 14 15 17 42; do test -d "$TEST_DRIVE/$id"; done
)
echo "PRIVATE_TRANSFER_RETENTION_TESTS_PASS"
