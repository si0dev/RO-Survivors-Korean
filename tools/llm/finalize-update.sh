#!/usr/bin/env bash
# Reconcile verified results against current sources and publish only translation data.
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
# Preserve any already-open legacy reviewed candidate during migration.
[[ "$(open_auto_prs)" == 0 ]] || defer
execution_sha=$(git rev-parse HEAD)
published=$(mktemp -d "$RUNNER_TEMP/ro-finalize-release.XXXXXX")
trap 'rm -rf "$published"' EXIT

for attempt in 1 2 3; do
  if [[ "$attempt" != 1 ]]; then
    git restore --source=HEAD --staged --worktree translations/
  fi
  git fetch --no-tags origin refs/heads/main
  latest=$(git rev-parse FETCH_HEAD)
  if [[ "$latest" != "$execution_sha" ]] && ! git diff --quiet "$execution_sha" "$latest" -- src/ tools/ package.json; then
    # Do not run an old semantic approval under newly changed criteria.
    if ! node tools/llm/update-transfer.mjs compatible "$execution_sha" "$latest"; then
      echo '::error::Translation verification inputs changed; retaining sealed data for review.'
      exit 1
    fi
  fi
  git switch --detach "$latest"
  git fetch --no-tags origin refs/heads/translation-data
  release=$(git rev-parse FETCH_HEAD)
  git show "$release:ko.json" > "$published/ko.json"
  git show "$release:manifest.json" > "$published/manifest.json"

  node tools/llm/extract-update.mjs "$UPDATE_DIR/current-game.json" --all
  node tools/extract-wiki.mjs --output "$UPDATE_DIR/current-wiki.json" --all
  node tools/llm/update.mjs apply-current "$UPDATE_DIR" "$LLM_DIR" "$published"
  count=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").candidates')
  npm run build
  # Validate the exact previous publication before committing anything.
  node tools/publish-data.mjs "$published"
  data_changed=true
  if cmp -s dist/published/ko.json "$published/ko.json" && cmp -s dist/published/manifest.json "$published/manifest.json"; then data_changed=false; fi
  if [[ "$count" == 0 && "$data_changed" == false ]] && git diff --quiet -- translations/; then
    git fetch --no-tags origin refs/heads/main
    if [[ "$(git rev-parse FETCH_HEAD)" != "$latest" ]]; then
      echo "Main changed during comparison; retrying from the new head ($attempt/3)."
      continue
    fi
    git fetch --no-tags origin refs/heads/translation-data
    if [[ "$(git rev-parse FETCH_HEAD)" != "$release" ]]; then
      echo "Published data changed during comparison; retrying ($attempt/3)."
      continue
    fi
    output deferred false
    output committed false
    output count 0
    exit 0
  fi

  npm test
  node --check dist/ro-ko.user.js
  if [[ "$data_changed" == true ]]; then
    # Management may already contain unshipped manual edits. Validate every
    # changed record in the exact proposed release against the fresh snapshot.
    node tools/verify-current-records.mjs verify "$published/ko.json" "$UPDATE_DIR/current-game.json" "$UPDATE_DIR/current-wiki.json"
    node tools/extract-wiki.mjs --verify
  fi
  expected=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").build')
  test "$(node tools/llm/extract-update.mjs --build-only)" = "$expected"

  git add translations/
  # A production model is never authorized to change engine, code, CI or policy.
  if git diff --cached --name-only | grep -Ev '^translations/(catalog|common|game-talents-fixed|game-talents-variable-a|game-talents-variable-b|wiki-fixed|wiki-variable|news)\.json$' | grep . >/dev/null; then
    echo '::error::Automatic candidate contains a non-translation path.'
    exit 1
  fi
  git diff --quiet
  node --input-type=module <<'JS'
import {readFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import assert from 'node:assert/strict';
const old=name=>JSON.parse(execFileSync('git',['show','HEAD:translations/'+name+'.json'],{encoding:'utf8'}));
const next=name=>JSON.parse(readFileSync('translations/'+name+'.json','utf8'));
function policy(catalog){
 delete catalog.parts.extra.version;
 delete catalog.parts.extra.gameBuild;
 delete catalog.reviewHolds;
 return catalog;
}
assert.deepEqual(policy(next('catalog')),policy(old('catalog')),'Automatic publication changed catalog policy');
const review=next('catalog').reviewHolds??{};
const summary=JSON.parse(readFileSync(process.env.UPDATE_DIR+'/summary.json','utf8'));
assert.deepEqual(review,summary.reviewState??old('catalog').reviewHolds??{},'Unexpected review-state changes');
for(const [id,item] of Object.entries(review)){
 assert.match(id,/^[a-f0-9]{64}$/);
 assert.deepEqual(Object.keys(item).sort(),['attempts','sourceHash']);
 assert.match(item.sourceHash,/^[a-f0-9]{64}$/);
 assert.ok(Array.isArray(item.attempts)&&item.attempts.length>=1&&item.attempts.length<=2&&new Set(item.attempts).size===item.attempts.length&&item.attempts.every(a=>typeof a==='string'&&/^[1-9][0-9]*$/.test(a)));
}
const common=old('common');
for(const [id,record] of Object.entries(next('common')))assert.deepEqual(record,common[id],'Automatic publication changed an approved shared translation');
JS
  git fetch --no-tags origin refs/heads/main
  if [[ "$(git rev-parse FETCH_HEAD)" != "$latest" ]]; then
    echo "Main changed during final validation; retrying from the new head ($attempt/3)."
    continue
  fi
  git fetch --no-tags origin refs/heads/translation-data
  if [[ "$(git rev-parse FETCH_HEAD)" != "$release" ]]; then
    echo "Published data changed during final validation; retrying ($attempt/3)."
    continue
  fi
  [[ "$(manual_count)" == 0 ]] || defer
  [[ "$(open_auto_prs)" == 0 ]] || defer

  if ! git diff --cached --quiet; then
    git config user.name "github-actions[bot]"
    git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
    git commit -m "Publish verified Korean translation data"
    gh auth setup-git
    if ! git push origin HEAD:refs/heads/main; then
      git fetch --no-tags origin refs/heads/main
      if [[ "$(git rev-parse FETCH_HEAD)" != "$latest" ]]; then
        echo "Main changed at publication; retrying ($attempt/3)."
        continue
      fi
      output retryable true
      exit 1
    fi
  fi
  output manual_review "$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").manualReview??0')"
  if [[ "$data_changed" == false ]]; then
    output deferred false
    output committed true
    output count "$count"
    exit 0
  fi
  # Pushes made by GITHUB_TOKEN do not trigger the existing deployment CI.
  # If dispatch fails, a later run compares the real published data again.
  partial=$(node -p 'require(process.env.UPDATE_DIR+"/summary.json").unresolved.length>0')
  committed_sha=$(git rev-parse HEAD)
  for dispatch_attempt in 1 2 3; do
    if gh workflow run ci.yml --ref main -f "translation_commit=$committed_sha" -f "translation_partial=$partial" -f "translation_recovered=${RECOVERED:-false}"; then
      output deferred false
      output committed true
      output count "$count"
      exit 0
    fi
    sleep 5
  done
  echo '::error::Verified management data retained; deployment dispatch failed.'
  output retryable true
  exit 1
done

echo "Main or published data changed during all finalization attempts; retaining verified results privately." >&2
defer
