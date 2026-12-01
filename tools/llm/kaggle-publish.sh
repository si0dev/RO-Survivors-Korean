#!/usr/bin/env bash
# CI-only publisher: seal cumulative validated results before each handoff.
# Never pass GitHub/Drive credentials to the remote model session.
set -euo pipefail
umask 077
wave="$1"
[[ "$wave" =~ ^[0-3]$ ]]
export AUDIT_SEAL_SECRET="$RCLONE_CONFIG_SECRET"
node tools/llm/update-transfer.mjs pack-result "$RO_KAGGLE_LLM_DIR" "$RUNNER_TEMP/translation-result"
bash tools/llm/drive-transfer.sh put result "$RUNNER_TEMP/translation-result"
export UPDATE_DIR="$RUNNER_TEMP/ro-update" LLM_DIR="$RO_KAGGLE_LLM_DIR"
branch=automation/translation-update
state="$RUNNER_TEMP/kaggle-published-commit"
root=$(pwd)
work=$(mktemp -d "$RUNNER_TEMP/kaggle-publish.XXXXXX")
cleanup() {
  cd "$root"
  git worktree remove --force "$work" >/dev/null 2>&1 || rm -rf "$work"
  rm -f "$RUNNER_TEMP/kaggle-validation.log"
}
trap cleanup EXIT
presentation=(':(exclude).github/workflows/extract-wiki.yml' ':(exclude).github/workflows/kaggle-replica.yml' ':(exclude).github/workflows/cleanup-actions-history.yml' ':(exclude)src/browser.mjs' ':(exclude)src/session.mjs' ':(exclude)package.json' ':(exclude)test/update-notice.test.mjs')
git fetch --no-tags origin refs/heads/main
latest=$(git rev-parse FETCH_HEAD)
remote=$(git ls-remote origin "refs/heads/$branch" | cut -f1)
open=$(gh pr list --state open --head "$branch" --json number --jq length)
baseline="$GITHUB_SHA"
base="$latest"
if [[ -e "$state" ]]; then
  mapfile -t state_values < "$state"
  previous="${state_values[0]}"
  baseline="${state_values[1]}"
  [[ "$previous" =~ ^[a-f0-9]{40}$ && "$baseline" =~ ^[a-f0-9]{40}$ ]]
  if [[ "$open" == 1 ]]; then
    [[ "$remote" == "$previous" ]]
    base="$previous"
  elif [[ "$open" == 0 ]]; then
    # The preceding wave may already have been merged (including squash).
    # Only an exact match of its translation tree permits continuing on main.
    merged=$(gh pr list --state merged --head "$branch" --json headRefOid --jq '[.[] | .headRefOid] | join(" ")')
    [[ " $merged " == *" $previous "* ]]
    [[ -z "$remote" || "$remote" == "$previous" ]]
    git diff --quiet "$previous" "$latest" -- translations/
    baseline="$latest"
    base="$latest"
  else
    exit 1
  fi
else
  [[ "$open" == 0 ]]
fi
# Preserve the existing stale-input and runtime guards. Never overwrite
# unrelated translation changes; the sealed cumulative result survives failure.
git diff --quiet "$baseline" "$latest" -- . "${presentation[@]}"
git diff --quiet "$GITHUB_SHA" "$latest" -- . ':(exclude)translations/**' "${presentation[@]}"
node --input-type=module -e '
 import {execFileSync} from "node:child_process";
 import {wikiRuntimeKey} from "./tools/wiki-verification-key.mjs";
 const key=sha=>wikiRuntimeKey(...["src/browser.mjs","src/session.mjs","package.json"].map(path=>execFileSync("git",["show",sha+":"+path],{encoding:"utf8"})));
 if(key(process.argv[1])!==key(process.argv[2]))throw Error("TRANSLATION_RUNTIME_CHANGED");
' "$GITHUB_SHA" "$latest"
git worktree add --detach "$work" "$base"
ln -s "$root/node_modules" "$work/node_modules"
cd "$work"
if ! node tools/llm/update.mjs apply "$UPDATE_DIR" "$LLM_DIR" >"$RUNNER_TEMP/kaggle-validation.log" 2>&1; then
  echo "KAGGLE_WAVE_APPLY_FAILED=$wave"
  exit 1
fi
count=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").candidates')
[[ "$count" != 0 ]]
# Preserve the same candidate build and live wiki application validation.
if ! (npm test && npm run build && node --check dist/ro-ko.user.js && node tools/extract-wiki.mjs --verify) >>"$RUNNER_TEMP/kaggle-validation.log" 2>&1; then
  echo "KAGGLE_WAVE_VALIDATION_FAILED=$wave"
  exit 1
fi
expected=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").build')
test "$(node tools/llm/extract-update.mjs --build-only)" = "$expected"
git fetch --no-tags origin refs/heads/main
test "$(git rev-parse FETCH_HEAD)" = "$latest"
git add translations/
git diff --cached --quiet && exit 1
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Prepare verified Korean translation wave $wave"
gh auth setup-git
git push --force-with-lease="refs/heads/$branch:$remote" origin "HEAD:refs/heads/$branch"
commit=$(git rev-parse HEAD)
test "$(git ls-remote origin "refs/heads/$branch" | cut -f1)" = "$commit"
printf '%s\n%s\n' "$commit" "$baseline" > "$state"
if [[ "$open" == 0 ]]; then
  gh pr create --base main --head "$branch" --title "Korean translation update" --body "Verified translation candidates delivered in waves. Existing review and validation requirements apply. Rejected rows are not imported."
else
  test "$(gh pr list --state open --head "$branch" --json number --jq length)" = 1
fi
echo "KAGGLE_WAVE_PUBLISHED=$wave candidates=$count"
