#!/usr/bin/env bash
# Reconcile verified results against the newest source and translation data.
# Only this short publication phase is serialized by the workflow.
set -euo pipefail
umask 077

output() { printf '%s=%s\n' "$1" "$2" >> "$GITHUB_OUTPUT"; }
defer() {
  echo "Finalization deferred; verified results remain in private temporary storage."
  output deferred true
  output committed false
  output count 0
  exit 0
}
open_auto_prs() {
  gh pr list --state open --base main --json headRefName --jq '[.[] | select(.headRefName | startswith("automation/translation-update"))] | length'
}
manual_count() {
  bash tools/llm/drive-transfer.sh state-count
}

[[ "$(manual_count)" == 0 ]] || defer
[[ "$(open_auto_prs)" == 0 ]] || defer

branch="automation/translation-update-$GITHUB_RUN_ID"
for attempt in 1 2 3; do
  if [[ "$attempt" != 1 ]]; then
    git restore --source=HEAD --staged --worktree translations/
  fi
  git fetch --no-tags origin refs/heads/main
  latest=$(git rev-parse FETCH_HEAD)
  git switch --detach "$latest"

  node tools/llm/extract-update.mjs "$UPDATE_DIR/current-game.json" --all
  node tools/extract-wiki.mjs --output "$UPDATE_DIR/current-wiki.json" --all
  node tools/llm/update.mjs apply-current "$UPDATE_DIR" "$LLM_DIR"
  count=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").candidates')
  if [[ "$count" == 0 ]]; then
    git fetch --no-tags origin refs/heads/main
    if [[ "$(git rev-parse FETCH_HEAD)" != "$latest" ]]; then
      echo "Main changed during comparison; retrying from the new head ($attempt/3)."
      continue
    fi
    output deferred false
    output committed false
    output count 0
    exit 0
  fi

  npm test
  npm run build
  node --check dist/ro-ko.user.js
  node tools/extract-wiki.mjs --verify
  expected=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").build')
  test "$(node tools/llm/extract-update.mjs --build-only)" = "$expected"

  git fetch --no-tags origin refs/heads/main
  if [[ "$(git rev-parse FETCH_HEAD)" != "$latest" ]]; then
    echo "Main changed during final validation; retrying from the new head ($attempt/3)."
    continue
  fi
  [[ "$(manual_count)" == 0 ]] || defer
  [[ "$(open_auto_prs)" == 0 ]] || defer

  git switch -C "$branch" "$latest"
  git add translations/
  if git diff --cached --quiet; then
    output deferred false
    output committed false
    output count 0
    exit 0
  fi
  git config user.name "github-actions[bot]"
  git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
  git commit -m "Prepare verified Korean translation update"
  gh auth setup-git
  old=$(git ls-remote origin "refs/heads/$branch" | cut -f1)
  git push --force-with-lease="refs/heads/$branch:$old" origin "HEAD:refs/heads/$branch"
  test "$(git ls-remote origin "refs/heads/$branch" | cut -f1)" = "$(git rev-parse HEAD)"
  summary=$(node -p 'const s=require(process.env.UPDATE_DIR+"/summary.json"); "Build "+s.build+"; memory "+s.memory+"; model candidates "+s.model+"; conflict/source skips "+s.skipped.length+"; unresolved "+s.unresolved.length')
  if ! gh pr create --draft --base main --head "$branch" --title "Korean translation update" --body "$summary. Review this exact commit, then use publish-reviewed in Automatic translation update. Live sources and main are rechecked before a non-forced fast-forward."; then
    output retryable true
    exit 1
  fi
  output deferred false
  output committed true
  output count "$count"
  exit 0
done

echo "Main changed during all finalization attempts; retaining verified results privately." >&2
defer
