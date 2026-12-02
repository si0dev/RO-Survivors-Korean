#!/usr/bin/env bash
# Exercise the actual reviewed-publish shell path against isolated Git repos.
# Only the external game, Drive and gh services are mocked; git is real.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for scenario in success manual stale source-changed race; do
  box="$tmp/$scenario"
  mkdir -p "$box/bin" "$box/runner"
  git init -q --bare --initial-branch=main "$box/origin"
  git clone -q "$box/origin" "$box/work"
  (
    cd "$box/work"
    git config user.name test
    git config user.email test@example.invalid
    mkdir -p tools/llm translations
    printf 'base\n' > translations/fixture.json
    cat > tools/llm/drive-transfer.sh <<'SH'
case "$1" in
  state-count) if [[ "$TEST_MODE" == manual ]]; then echo 1; else echo 0; fi ;;
  get) mkdir -p "$3" ;;
  delete) echo "delete $4" >> "$TEST_LOG" ;;
  *) exit 1 ;;
esac
SH
    cat > tools/llm/update-transfer.mjs <<'JS'
import {mkdirSync} from 'node:fs';
for(const p of process.argv.slice(4)) mkdirSync(p,{recursive:true});
JS
    cat > tools/llm/extract-update.mjs <<'JS'
import {writeFileSync} from 'node:fs';
if(process.argv[2]==='--build-only') console.log('fixture');
else writeFileSync(process.argv[2],'{}');
JS
    cat > tools/extract-wiki.mjs <<'JS'
import {writeFileSync} from 'node:fs';
if(process.argv.includes('--output')) writeFileSync(process.argv[3],'{}');
JS
    cat > tools/llm/update.mjs <<'JS'
import {writeFileSync} from 'node:fs';
writeFileSync('translations/fixture.json',process.env.TEST_MODE==='source-changed'?'changed\n':'reviewed\n');
writeFileSync(process.env.UPDATE_DIR+'/summary.json','{"build":"fixture"}');
JS
    cat > package.json <<'JSON'
{"scripts":{"test":"node -e \"\"","build":"mkdir -p dist && touch dist/ro-ko.user.js"}}
JSON
    printf 'dist/\n' > .gitignore
    git add .
    git commit -qm base
    git push -q origin main
    base=$(git rev-parse HEAD)
    git switch -qc automation/translation-update-1
    printf 'reviewed\n' > translations/fixture.json
    git commit -qam reviewed
    approved=$(git rev-parse HEAD)
    git push -q origin HEAD
    git switch -q main
    git switch -qc rival
    printf 'manual\n' > translations/fixture.json
    git commit -qam manual
    rival=$(git rev-parse HEAD)
    if [[ "$scenario" == stale ]]; then git push -q origin "$rival:refs/heads/main"; fi
    git switch -q main
    cat > "$box/bin/gh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "pr view")
    state=OPEN
    if [[ -f "$TEST_CLOSED" ]]; then state=CLOSED; fi
    printf '{"state":"%s","baseRefName":"main","headRefName":"automation/translation-update-1","headRefOid":"%s","isCrossRepository":false}\n' "$state" "$APPROVED_SHA"
    ;;
  "api repos/si0dev/RO-Survivors-Korean/actions/runs/1")
    printf '{"status":"completed","head_branch":"main","head_repository":{"full_name":"si0dev/RO-Survivors-Korean"},"path":".github/workflows/auto-translate.yml"}\n'
    ;;
  "auth setup-git")
    if [[ "$TEST_MODE" == race ]]; then git push -q origin "$TEST_RIVAL:refs/heads/main"; fi
    ;;
  "pr close") touch "$TEST_CLOSED"; echo closed >> "$TEST_LOG" ;;
  "workflow run") printf '%s\n' "$*" >> "$TEST_LOG" ;;
  *) exit 1 ;;
esac
SH
    chmod +x "$box/bin/gh"
    export PATH="$box/bin:$PATH" TEST_MODE="$scenario" TEST_RIVAL="$rival" TEST_LOG="$box/log" TEST_CLOSED="$box/closed"
    export GITHUB_REPOSITORY=si0dev/RO-Survivors-Korean GITHUB_RUN_ID=9 RUNNER_TEMP="$box/runner" CANDIDATE_PR=1 APPROVED_SHA="$approved"
    : > "$TEST_LOG"
    if [[ "$scenario" == manual ]]; then
      if bash "$root/tools/llm/publish-reviewed.sh"; then exit 1; fi
      test ! -s "$TEST_LOG"
    else
      bash "$root/tools/llm/publish-reviewed.sh"
    fi
    actual=$(git --git-dir="$box/origin" rev-parse main)
    case "$scenario" in
      success)
        test "$actual" = "$approved"
        grep -Fq 'workflow run ci.yml --ref main' "$TEST_LOG"
        grep -Fxq 'delete 1' "$TEST_LOG"
        ;;
      stale|race)
        test "$actual" = "$rival"
        grep -Fq 'recover_run=1' "$TEST_LOG"
        ! grep -Fq 'workflow run ci.yml' "$TEST_LOG"
        ! grep -Fxq 'delete 1' "$TEST_LOG"
        ;;
      source-changed)
        test "$actual" = "$base"
        grep -Fq 'recover_run=1' "$TEST_LOG"
        ! grep -Fq 'workflow run ci.yml' "$TEST_LOG"
        ! grep -Fxq 'delete 1' "$TEST_LOG"
        ;;
      manual) test "$actual" = "$base" ;;
    esac
    echo "REVIEWED_PUBLICATION_PASS $scenario"
  )
done

# Test the unattended path against a real remote, without real game/Drive access.
for scenario in success manual policy-change invalid race review-only invalid-review-state stale-management; do
  box="$tmp/auto-$scenario"
  mkdir -p "$box/bin" "$box/runner" "$box/update" "$box/llm"
  git init -q --bare --initial-branch=main "$box/origin"
  git clone -q "$box/origin" "$box/work"
  (
    cd "$box/work"
    git config user.name test
    git config user.email test@example.invalid
    mkdir -p tools/llm translations
    printf '{"schema":1,"parts":{"extra":{"version":"1.0.0","gameBuild":"old"}},"retired":{}}\n' > translations/catalog.json
    printf '{}\n' > translations/common.json
    printf '{}\n' > translations/game-talents-fixed.json
    printf 'original\n' > policy.txt
    printf 'dist/\n' > .gitignore
    cat > tools/llm/drive-transfer.sh <<'SH'
case "$1" in
  state-count) if [[ "$TEST_MODE" == manual ]]; then echo 1; else echo 0; fi ;;
  *) exit 1 ;;
esac
SH
    cat > tools/llm/extract-update.mjs <<'JS'
import {writeFileSync} from 'node:fs';
if(process.argv[2]==='--build-only') console.log('fixture');
else writeFileSync(process.argv[2],'{}');
JS
    cat > tools/extract-wiki.mjs <<'JS'
import {writeFileSync} from 'node:fs';
if(process.argv.includes('--output'))writeFileSync(process.argv[3],'{}');
JS
    cat > tools/llm/update.mjs <<'JS'
import {readFileSync,writeFileSync} from 'node:fs';
if(process.argv[2]!=='apply-current')process.exit(1);
const path='translations/catalog.json',catalog=JSON.parse(readFileSync(path));
if(process.env.TEST_MODE==='review-only'||process.env.TEST_MODE==='invalid-review-state'){
 const state={['a'.repeat(64)]:{sourceHash:'b'.repeat(64),attempts:['8','9']}};
 catalog.reviewHolds=process.env.TEST_MODE==='invalid-review-state'?{bad:{sourceHash:'b'.repeat(64),attempts:['8','9']}}:state;
 writeFileSync(path,JSON.stringify(catalog));
 writeFileSync(process.env.UPDATE_DIR+'/summary.json',JSON.stringify({build:'fixture',candidates:0,memory:0,model:0,skipped:[],unresolved:[],reviewState:state,manualReview:1}));
 process.exit(0);
}
catalog.parts.extra.version='1.0.1';
catalog.parts.extra.gameBuild='fixture';
if(process.env.TEST_MODE==='policy-change')catalog.retired={bad:'bad'};
writeFileSync(path,JSON.stringify(catalog));
writeFileSync('translations/game-talents-fixed.json','{"fixture":"검증"}');
writeFileSync(process.env.UPDATE_DIR+'/summary.json','{"build":"fixture","candidates":1,"memory":0,"model":1,"skipped":[],"unresolved":[]}');
JS
    cat > tools/verify-current-records.mjs <<'JS'
if(process.argv[2]!=='verify')process.exit(1);
if(process.env.TEST_MODE==='stale-management')process.exit(1);
JS
    cat > tools/publish-data.mjs <<'JS'
import {mkdirSync,copyFileSync} from 'node:fs';
if(process.env.TEST_MODE==='invalid')process.exit(1);
if(['review-only','invalid-review-state'].includes(process.env.TEST_MODE)){
 mkdirSync('dist/published',{recursive:true});
 for(const name of ['ko.json','manifest.json'])copyFileSync(process.argv[2]+'/'+name,'dist/published/'+name);
}
console.log('Updated translation 1.0.1');
JS
    cat > package.json <<'JSON'
{"scripts":{"test":"node -e \"\"","build":"mkdir -p dist && touch dist/ro-ko.user.js"}}
JSON
    git add .
    git commit -qm base
    git push -q origin main
    base=$(git rev-parse HEAD)
    git switch -qc translation-data
    printf '{}\n' > ko.json
    printf '{}\n' > manifest.json
    git add ko.json manifest.json
    git commit -qm release
    git push -q origin translation-data
    git switch -q main
    git switch -qc rival
    printf 'manual\n' > policy.txt
    git commit -qam manual
    rival=$(git rev-parse HEAD)
    git switch -q main
    cat > "$box/bin/gh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "pr list") echo 0 ;;
  "auth setup-git")
    if [[ "$TEST_MODE" == race && ! -f "$TEST_LOG.raced" ]]; then
      touch "$TEST_LOG.raced"
      git push -q origin "$TEST_RIVAL:refs/heads/main"
    fi ;;
  "workflow run") printf '%s\n' "$*" >> "$TEST_LOG" ;;
  *) exit 1 ;;
esac
SH
    chmod +x "$box/bin/gh"
    export PATH="$box/bin:$PATH" TEST_MODE="$scenario" TEST_RIVAL="$rival" TEST_LOG="$box/log"
    export GITHUB_REPOSITORY=si0dev/RO-Survivors-Korean GITHUB_RUN_ID=9 RUNNER_TEMP="$box/runner" GITHUB_OUTPUT="$box/output" UPDATE_DIR="$box/update" LLM_DIR="$box/llm"
    : > "$TEST_LOG"; : > "$GITHUB_OUTPUT"
    if [[ "$scenario" == policy-change || "$scenario" == invalid || "$scenario" == invalid-review-state || "$scenario" == stale-management ]]; then
      if bash "$root/tools/llm/finalize-update.sh"; then exit 1; fi
    else
      bash "$root/tools/llm/finalize-update.sh"
    fi
    actual=$(git --git-dir="$box/origin" rev-parse main)
    case "$scenario" in
      success|race)
        if [[ "$scenario" == race ]]; then parent="$rival"; else parent="$base"; fi
        test "$(git --git-dir="$box/origin" rev-parse "$actual^")" = "$parent"
        test "$(git --git-dir="$box/origin" show "$actual:translations/game-talents-fixed.json")" = '{"fixture":"검증"}'
        grep -Fq 'workflow run ci.yml --ref main' "$TEST_LOG"
        ;;
      review-only)
        test "$(git --git-dir="$box/origin" rev-parse "$actual^")" = "$base"
        test "$(git --git-dir="$box/origin" diff --name-only "$base" "$actual")" = translations/catalog.json
        test ! -s "$TEST_LOG"
        grep -Fxq 'manual_review=1' "$GITHUB_OUTPUT"
        ;;
      manual|policy-change|invalid|invalid-review-state|stale-management)
        test "$actual" = "$base"
        test ! -s "$TEST_LOG"
        ;;
    esac
    echo "AUTOMATIC_PUBLICATION_PASS $scenario"
  )
done


# Exercise the existing deployment step itself against a real git remote.
# Extract only the step shell (no GitHub credentials or external services).
python - "$root/.github/workflows/ci.yml" "$tmp/deploy.sh" <<'PY'
import pathlib,sys
s=pathlib.Path(sys.argv[1]).read_text()
block=s.split("      - name: Publish verified translation data and engine\n",1)[1].split("      - name: Notify completed translation publication",1)[0].split("        run: |\n",1)[1]
pathlib.Path(sys.argv[2]).write_text("\n".join(line[10:] for line in block.splitlines())+"\n")
PY
for scenario in automatic stale manual manual-invalid; do
  box="$tmp/deploy-$scenario"
  mkdir -p "$box"
  git init -q --bare --initial-branch=main "$box/origin"
  git clone -q "$box/origin" "$box/work"
  (
    cd "$box/work"
    git config user.name test
    git config user.email test@example.invalid
    mkdir -p tools/llm
    printf 'dist/\n' > .gitignore
    cat > tools/publish-data.mjs <<'JS'
import {mkdirSync,writeFileSync} from 'node:fs';
mkdirSync('dist/published',{recursive:true});
writeFileSync('dist/published/ko.json','new translation');
writeFileSync('dist/published/manifest.json','new manifest');
JS
    cat > tools/publish-engine.mjs <<'JS'
import {mkdirSync,writeFileSync} from 'node:fs';
mkdirSync('dist/published',{recursive:true});
writeFileSync('dist/published/ro-ko.meta.js','new engine metadata');
writeFileSync('dist/published/ro-ko.user.js','new engine script');
JS
    cat > tools/verify-current-records.mjs <<'JS'
if(process.argv[2]==='changed')console.log('1');
else if(process.env.TEST_MODE==='manual-invalid')process.exit(1);
JS
    printf 'exit 0\n' > tools/ci-dependencies.sh
    cat > tools/llm/extract-update.mjs <<'JS'
import {writeFileSync} from 'node:fs';
if(process.argv[2]==='--build-only')console.log('fixture');
else writeFileSync(process.argv[2],'{"build":"fixture"}');
JS
    cat > tools/extract-wiki.mjs <<'JS'
import {writeFileSync} from 'node:fs';
writeFileSync(process.argv[3],'{"build":"fixture"}');
JS
    git add . && git commit -qm base && git push -q origin main
    export GITHUB_SHA=$(git rev-parse HEAD)
    git switch -qc translation-data
    printf 'old translation' > ko.json
    printf 'old manifest' > manifest.json
    printf 'old engine metadata' > ro-ko.meta.js
    printf 'old engine script' > ro-ko.user.js
    git add . && git commit -qm released && git push -q origin translation-data
    git switch -q main
    export GITHUB_OUTPUT="$box/output"
    : > "$GITHUB_OUTPUT"
    export TRANSLATION_COMMIT= TEST_MODE="$scenario" RUNNER_TEMP="$box"
    case "$scenario" in
      automatic) TRANSLATION_COMMIT="$GITHUB_SHA";;
      stale) TRANSLATION_COMMIT=$(git rev-parse translation-data);;
    esac
    if [[ "$scenario" == manual-invalid ]]; then
      if bash "$tmp/deploy.sh"; then exit 1; fi
    else
      bash "$tmp/deploy.sh"
    fi
    engine=$(git --git-dir="$box/origin" show translation-data:ro-ko.user.js)
    data=$(git --git-dir="$box/origin" show translation-data:ko.json)
    case "$scenario" in
      automatic) test "$engine" = 'old engine script'; test "$data" = 'new translation';;
      stale|manual-invalid) test "$engine" = 'old engine script'; test "$data" = 'old translation';;
      manual) test "$engine" = 'new engine script'; test "$data" = 'new translation';;
    esac
    echo "DEPLOYMENT_ISOLATION_PASS $scenario"
  )
done


# The run's checkout can be older than main after another automatic/manual
# commit. Refresh management files, not the execution code, before planning.
(
  box="$tmp/inventory-refresh"
  mkdir -p "$box"
  git init -q --bare --initial-branch=main "$box/origin"
  git clone -q "$box/origin" "$box/work"
  cd "$box/work"
  git config user.name test
  git config user.email test@example.invalid
  mkdir -p translations src
  printf 'old\n' > translations/fixture.json
  printf 'engine\n' > src/fixture.mjs
  git add . && git commit -qm base && git push -q origin main
  baseline=$(git rev-parse HEAD)
  git switch -qc latest
  printf 'manual corrected\n' > translations/fixture.json
  git commit -qam translation && git push -q origin HEAD:main
  git switch -q --detach "$baseline"
  node "$root/tools/llm/update-transfer.mjs" refresh-management "$baseline"
  test "$(cat translations/fixture.json)" = 'manual corrected'
  test "$(git rev-parse HEAD)" = "$baseline"
  test "$(cat src/fixture.mjs)" = engine
  git restore translations/
  git switch -q latest
  printf 'changed engine\n' > src/fixture.mjs
  git commit -qam engine && git push -q origin HEAD:main
  git switch -q --detach "$baseline"
  if node "$root/tools/llm/update-transfer.mjs" refresh-management "$baseline"; then exit 1; fi
  test "$(cat translations/fixture.json)" = old
  test "$(cat src/fixture.mjs)" = engine
  echo "CURRENT_MANAGEMENT_REFRESH_PASS"
)
