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
