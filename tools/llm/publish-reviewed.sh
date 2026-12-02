#!/usr/bin/env bash
# Publish only a reviewed, unchanged automatic candidate. Never force main.
set -euo pipefail
umask 077
[[ "$CANDIDATE_PR" =~ ^[1-9][0-9]*$ && "$APPROVED_SHA" =~ ^[0-9a-f]{40}$ ]]
[[ "$GITHUB_REPOSITORY" == si0dev/RO-Survivors-Korean ]]
[[ "$(bash tools/llm/drive-transfer.sh state-count)" == 0 ]] || { echo "Manual translation is active; reviewed candidate retained."; exit 1; }
pr_info() {
  gh pr view "$CANDIDATE_PR" --json state,baseRefName,headRefName,headRefOid,isCrossRepository
}
info=$(pr_info)
jq -e --arg sha "$APPROVED_SHA" '.state=="OPEN" and .baseRefName=="main" and .headRefOid==$sha and .isCrossRepository==false and (.headRefName|test("^automation/translation-update-[0-9]+$"))' <<< "$info" >/dev/null
branch=$(jq -r .headRefName <<< "$info")
source_run=$(sed 's/^automation\/translation-update-//' <<< "$branch")
source=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$source_run")
jq -e --arg repo "$GITHUB_REPOSITORY" '.status=="completed" and .head_branch=="main" and .head_repository.full_name==$repo and .path==".github/workflows/auto-translate.yml"' <<< "$source" >/dev/null
stale() {
  # Keep the encrypted inputs; the replacement diff needs fresh review.
  [[ "$(pr_info | jq -r .headRefOid)" == "$APPROVED_SHA" ]]
  gh pr close "$CANDIDATE_PR" --comment "Reviewed candidate became stale. Retaining sealed results for fresh reconciliation; no GPU rerun."
  gh workflow run auto-translate.yml --ref main -f operation=translate -f "recover_run=$source_run"
  echo "Stale candidate was not published."
  exit 0
}
git fetch --no-tags origin "$APPROVED_SHA"
git fetch --no-tags origin refs/heads/main
latest=$(git rev-parse FETCH_HEAD)
[[ "$(git rev-parse "$APPROVED_SHA^")" == "$latest" ]] || stale
[[ "$(git rev-list --parents -n 1 "$APPROVED_SHA" | wc -w)" == 2 ]]
if git diff --name-only "$latest" "$APPROVED_SHA" | grep -v '^translations/' >/dev/null; then
  echo "Candidate contains non-translation changes; refusing publication." >&2
  exit 1
fi
tmp=$(mktemp -d "$RUNNER_TEMP/ro-reviewed.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
export UPDATE_DIR="$tmp/update" LLM_DIR="$tmp/llm"
bash tools/llm/drive-transfer.sh get input "$tmp/input" "$source_run"
bash tools/llm/drive-transfer.sh get result "$tmp/result" "$source_run"
GITHUB_RUN_ID="$source_run" node tools/llm/update-transfer.mjs unpack-plan "$tmp/input" "$UPDATE_DIR" "$LLM_DIR"
GITHUB_RUN_ID="$source_run" node tools/llm/update-transfer.mjs unpack-result "$tmp/result" "$LLM_DIR"
git switch --detach "$latest"
node tools/llm/extract-update.mjs "$UPDATE_DIR/current-game.json" --all
node tools/extract-wiki.mjs --output "$UPDATE_DIR/current-wiki.json" --all
node tools/llm/update.mjs apply-current "$UPDATE_DIR" "$LLM_DIR"
git add translations/
git diff --cached --quiet "$APPROVED_SHA" -- translations/ || stale
npm test
npm run build
node --check dist/ro-ko.user.js
node tools/extract-wiki.mjs --verify
expected=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").build')
test "$(node tools/llm/extract-update.mjs --build-only)" = "$expected"
[[ "$(bash tools/llm/drive-transfer.sh state-count)" == 0 ]] || { echo "Manual translation is active; candidate retained."; exit 1; }
[[ "$(pr_info | jq -r '.headRefOid+" "+.state')" == "$APPROVED_SHA OPEN" ]]
git fetch --no-tags origin refs/heads/main
[[ "$(git rev-parse FETCH_HEAD)" == "$latest" ]] || stale
gh auth setup-git
if ! git push origin "$APPROVED_SHA:refs/heads/main"; then
  git fetch --no-tags origin refs/heads/main
  [[ "$(git rev-parse FETCH_HEAD)" == "$latest" ]] || stale
  exit 1
fi
# GITHUB_TOKEN pushes do not trigger normal push workflows.
for attempt in 1 2 3; do
  if gh workflow run ci.yml --ref main -f "translation_commit=$APPROVED_SHA"; then
    # GitHub may mark the PR merged automatically. Close it if its exact
    # reviewed head is still open so it cannot block later integrations.
    after=$(pr_info)
    if [[ "$(jq -r .state <<< "$after")" == OPEN ]]; then
      [[ "$(jq -r .headRefOid <<< "$after")" == "$APPROVED_SHA" ]]
      if ! gh pr close "$CANDIDATE_PR" --comment "The exact reviewed commit was safely fast-forwarded to main."; then
        [[ "$(pr_info | jq -r .state)" != OPEN ]]
      fi
    fi
    bash tools/llm/drive-transfer.sh delete "" "" "$source_run"
    echo "Reviewed candidate committed; existing deployment CI dispatched."
    # The next sealed batch is independent of this reviewed publication.
    gh workflow run auto-translate.yml --ref main -f operation=drain-deferred
    exit 0
  fi
  sleep 5
done
echo "Reviewed commit is on main, but dispatching its existing deployment CI failed." >&2
exit 1
