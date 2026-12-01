#!/usr/bin/env bash
# Exercise the real selector with fake credentials and no provider requests.
set -euo pipefail
export RUNNER_TEMP=$(mktemp -d)
trap 'rm -rf "$RUNNER_TEMP"' EXIT
export GITHUB_RUN_ID=42
source tools/llm/workflow.sh
mkdir -p "$tmp"
# Replace only provider-facing operations; preserve the actual control flow.
select_colab_adc() { printf '%s\n' "$1" >> "$tmp/tried"; return 0; }
allocate_gpu() {
  local count
  count=$(wc -l < "$tmp/tried")
  if [ "$count" -lt 3 ]; then printf '%s\n' "billing and quota information" "TooManyAssignmentsError: precondition failed" "503 Service Unavailable" > "$tmp/gpu-session.log"; return 1; fi
  return 0
}
check() { return 0; }
# session-check is the only python call intercepted; policy is real.
python() {
  if [ "$1" = tools/llm/session-check.py ]; then
    printf '%s\n' "$2" >> "$tmp/checks"
    return 0
  fi
  command python "$@"
}
export COLAB_ADC_JSON=mock1 COLAB_ADC_JSON_V2=mock2 COLAB_ADC_JSON_V3=mock3
allocate_comparison_session
test "$(cat "$tmp/selected-adc-slot")" = 3
test "$(awk 'END{print NR}' "$tmp/tried")" = 3
test "$(awk 'END{print NR}' "$tmp/checks")" = 2
test -f "$tmp/comparison-session"
test -z "${COLAB_ADC_JSON:-}${COLAB_ADC_JSON_V2:-}${COLAB_ADC_JSON_V3:-}"
rm -f "$tmp/comparison-session" "$tmp/tried" "$tmp/checks"
export COLAB_ADC_JSON=mock1 COLAB_ADC_JSON_V2=mock2 COLAB_ADC_JSON_V3=mock3
allocate_gpu() { printf '%s\n' "HTTP 429 Too Many Requests: quota exceeded; 503 Service Unavailable" > "$tmp/gpu-session.log"; return 1; }
if allocate_comparison_session; then exit 1; fi
test "$(awk 'END{print NR}' "$tmp/tried")" = 1
test ! -e "$tmp/comparison-session"
# A failed post-check prohibits moving to another credential.
rm -f "$tmp/tried" "$tmp/checks"
allocate_gpu() { printf '%s\n' "503 Service Unavailable" > "$tmp/gpu-session.log"; return 1; }
python() { if [ "$1" = tools/llm/session-check.py ]; then return 1; fi; command python "$@"; }
if allocate_comparison_session; then exit 1; fi
test "$(awk 'END{print NR}' "$tmp/tried")" = 1
test -f "$tmp/comparison-session"
echo "COLAB_ADC_FAILOVER_TESTS_PASS"
