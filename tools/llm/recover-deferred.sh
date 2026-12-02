#!/usr/bin/env bash
# Invoked only inside the existing finalization queue. No GPU or fresh scan.
set -euo pipefail
[[ "$(bash tools/llm/drive-transfer.sh state-count)" == 0 ]] || exit 0
git fetch --no-tags origin refs/heads/main
latest=$(git rev-parse FETCH_HEAD)
prs=$(gh pr list --state open --base main --limit 100 --json number,headRefName,headRefOid,isCrossRepository)
while IFS=$'\t' read -r pr head branch; do
  [[ -n "$pr" ]] || continue
  [[ "$head" =~ ^[0-9a-f]{40}$ && "$branch" =~ ^automation/translation-update-[0-9]+$ ]]
  source_run=$(sed 's/^automation\/translation-update-//' <<< "$branch")
  source=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$source_run")
  if ! jq -e --arg repo "$GITHUB_REPOSITORY" '.status=="completed" and .head_branch=="main" and .head_repository.full_name==$repo and .path==".github/workflows/auto-translate.yml"' <<< "$source" >/dev/null; then
    continue
  fi
  git fetch --no-tags --depth=2 origin "$head"
  if [[ "$(git rev-parse "$head^")" == "$latest" ]]; then continue; fi
  # Do not close a candidate whose head changed while checking it.
  current=$(gh pr view "$pr" --json state,headRefOid)
  if [[ "$(jq -r '.state+" "+.headRefOid' <<< "$current")" == "OPEN $head" ]]; then
    gh pr close "$pr" --comment "Main changed after this candidate was created. Its sealed verified results will be reconciled again before fresh review."
  fi
done < <(jq -r '.[] | select(.isCrossRepository==false and (.headRefName|test("^automation/translation-update-[0-9]+$"))) | [.number,.headRefOid,.headRefName] | @tsv' <<< "$prs")
open=$(gh pr list --state open --base main --json headRefName --jq '[.[] | select(.headRefName | startswith("automation/translation-update"))] | length')
[[ "$open" == 0 ]] || exit 0
run=$(bash tools/llm/drive-transfer.sh find-deferred "$latest")
if [[ -n "$run" ]]; then
  gh workflow run auto-translate.yml --ref main -f operation=translate -f "recover_run=$run"
fi
