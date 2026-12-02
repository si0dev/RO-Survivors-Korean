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
  mkdir -p translations src tools/llm
  printf '{}\n' > package.json
  printf 'runtime\n' > src/browser.mjs
  printf 'session\n' > src/session.mjs
  printf '{"Discovery":"아이템 희귀도"}\n' > tools/llm/approved-terms.json
  printf 'verify original\n' > tools/llm/colab-review.py
  printf 'old\n' > translations/fixture.json
  printf 'engine\n' > src/fixture.mjs
  git add . && git commit -qm base && git push -q origin main
  baseline=$(git rev-parse HEAD)
  git switch -qc latest
  printf 'manual corrected\n' > translations/fixture.json
  git commit -qam translation && git push -q origin HEAD:main
  management=$(git rev-parse HEAD)
  node "$root/tools/llm/update-transfer.mjs" compatible "$baseline" "$management"
  git switch -q --detach "$baseline"
  node "$root/tools/llm/update-transfer.mjs" refresh-management "$baseline"
  test "$(cat translations/fixture.json)" = 'manual corrected'
  test "$(git rev-parse HEAD)" = "$baseline"
  test "$(cat src/fixture.mjs)" = engine
  git restore translations/
  git switch -q latest
  printf '{"Discovery":"발견 확률"}\n' > tools/llm/approved-terms.json
  git commit -qam glossary
  glossary=$(git rev-parse HEAD)
  if node "$root/tools/llm/update-transfer.mjs" compatible "$management" "$glossary"; then exit 1; fi
  printf 'verify changed\n' > tools/llm/colab-review.py
  git commit -qam verification
  if node "$root/tools/llm/update-transfer.mjs" compatible "$glossary" "$(git rev-parse HEAD)"; then exit 1; fi
  printf 'changed engine\n' > src/fixture.mjs
  git commit -qam engine && git push -q origin HEAD:main
  git switch -q --detach "$baseline"
  if node "$root/tools/llm/update-transfer.mjs" refresh-management "$baseline"; then exit 1; fi
  test "$(cat translations/fixture.json)" = old
  test "$(cat src/fixture.mjs)" = engine
  echo "CURRENT_MANAGEMENT_REFRESH_PASS"
)


# End-to-end acceptance: real planning, catalog, validation, build, finalization
# and deployment. Stub only the external game, Drive and GitHub interfaces.
(
  box="$tmp/integrated"
  mkdir -p "$box/bin" "$box/runner" "$box/update" "$box/llm" "$box/source" "$box/released"
  git init -q --bare --initial-branch=main "$box/origin"
  git clone -q "$box/origin" "$box/work"
  cd "$box/work"
  git config user.name test
  git config user.email test@example.invalid
  cp -R "$root/src" "$root/tools" .
  mkdir -p translations
  printf 'dist/\n' > .gitignore
  printf '{"version":"0.4.32","type":"module","scripts":{"build":"node tools/build.mjs","test":"node --check dist/ro-ko.user.js"}}\n' > package.json
  export GITHUB_REPOSITORY=si0dev/RO-Survivors-Korean GITHUB_RUN_ID=9 RUNNER_TEMP="$box/runner" GITHUB_OUTPUT="$box/output" UPDATE_DIR="$box/update" LLM_DIR="$box/llm" TEST_FIXTURE="$box/source" TEST_RELEASE="$box/released" TEST_LOG="$box/log"
  export PATH="$box/bin:$PATH"
  node --input-type=module <<'JS'
import assert from 'node:assert/strict';
import {writeFileSync as write} from 'node:fs';
import {identify} from './src/core.mjs';
import {buildCatalog,mergeRecords} from './tools/records.mjs';
import {preparePublication} from './tools/publish-data.mjs';
import {plan} from './tools/llm/update.mjs';
const rows=await Promise.all(['Settings','Damage +2','Damage +3','Damage +4','Damage +5'].map((en,i)=>identify({kind:'ui',key:'fixture-'+i,en})));
const [existing,verified,manual,missing,stale]=rows;
const changed=await identify({...stale,en:'Damage +6'});
const record=(row,ko)=>({sourceHash:row.sourceHash,ko,placeholders:[]});
const pack=entries=>({schema:1,version:'0.4.0',gameBuild:'fixture',entries});
const base=pack({[existing.id]:record(existing,'설정')}),extra=pack({});
const decisions={[existing.id]:{type:'fixed',reason:'stable-label'}};
const {catalog,files,common}=buildCatalog(base,extra,decisions);
for(const [name,data] of Object.entries({catalog,common,...files}))write('translations/'+name+'.json',JSON.stringify(data));
const release=await preparePublication(mergeRecords(base,extra));
write(process.env.TEST_RELEASE+'/ko.json',release.raw);
write(process.env.TEST_RELEASE+'/manifest.json',JSON.stringify(release.manifest));
const wiki={build:'fixture',rows:[]},game={build:'fixture',rows};
const p=await plan(game,wiki,mergeRecords(base,extra).entries,decisions,{attempt:'9',publishedEntries:JSON.parse(release.raw).entries});
assert.equal(p.pending.length,4);
write(process.env.UPDATE_DIR+'/plan.json',JSON.stringify(p));
const result=p.pending.filter(x=>x.source!=='Damage +4').map(x=>({id:x.id,ko:x.source.replace('Damage','피해'),status:'MODEL_VERIFIED'}));
write(process.env.LLM_DIR+'/verified.json',JSON.stringify(result));
write(process.env.TEST_FIXTURE+'/game.json',JSON.stringify({...game,rows:[existing,verified,manual,missing,changed]}));
write(process.env.TEST_FIXTURE+'/wiki.json',JSON.stringify(wiki));
write(process.env.TEST_FIXTURE+'/expected.json',JSON.stringify({existing,verified,manual,missing,stale,changed}));
JS
  cat > tools/llm/extract-update.mjs <<'JS'
import {copyFileSync,readFileSync} from 'node:fs';
const file=process.env.TEST_FIXTURE+'/game.json';
if(process.argv[2]==='--build-only')console.log(JSON.parse(readFileSync(file,'utf8')).build);
else copyFileSync(file,process.argv[2]);
JS
  cat > tools/extract-wiki.mjs <<'JS'
import {copyFileSync} from 'node:fs';
const i=process.argv.indexOf('--output');
if(i!==-1)copyFileSync(process.env.TEST_FIXTURE+'/wiki.json',process.argv[i+1]);
JS
  printf 'test "$1" = state-count && echo 0\n' > tools/llm/drive-transfer.sh
  cat > "$box/bin/gh" <<'SH'
#!/usr/bin/env bash
set -euo pipefail
case "$1 $2" in
  "pr list") echo 0 ;;
  "auth setup-git") exit 0 ;;
  "workflow run") printf '%s\n' "$*" >> "$TEST_LOG" ;;
  *) exit 1 ;;
esac
SH
  chmod +x "$box/bin/gh"
  git add . && git commit -qm baseline && git push -q origin main
  git switch -qc translation-data
  cp "$TEST_RELEASE/"{ko.json,manifest.json} .
  printf 'unchanged installed engine\n' > ro-ko.user.js
  printf 'unchanged installed metadata\n' > ro-ko.meta.js
  git add ko.json manifest.json ro-ko.user.js ro-ko.meta.js && git commit -qm release && git push -q origin translation-data
  git switch -q main
  # A human finishes the overlapping item after the model plan was prepared.
  node --input-type=module <<'JS'
import {readFileSync} from 'node:fs';
import {loadCatalog,saveParts} from './tools/records.mjs';
const {manual}=JSON.parse(readFileSync(process.env.TEST_FIXTURE+'/expected.json'));
const {base,extra}=await loadCatalog();
extra.entries[manual.id]={sourceHash:manual.sourceHash,ko:'피해량 +3',placeholders:[]};
extra.version='0.4.1';
await saveParts(base,extra,[manual]);
JS
  git add translations/ && git commit -qm manual && git push -q origin main
  manual_sha=$(git rev-parse HEAD)
  : > "$GITHUB_OUTPUT"; : > "$TEST_LOG"
  bash "$root/tools/llm/finalize-update.sh"
  export GITHUB_SHA=$(git rev-parse HEAD)
  test "$(git rev-parse HEAD^)" = "$manual_sha"
  test "$(git ls-remote origin refs/heads/main | cut -f1)" = "$GITHUB_SHA"
  git diff --name-only "$manual_sha" "$GITHUB_SHA" | grep -q '^translations/'
  if git diff --name-only "$manual_sha" "$GITHUB_SHA" | grep -v '^translations/'; then exit 1; fi
  grep -Fq "translation_commit=$GITHUB_SHA" "$TEST_LOG"
  grep -Fq 'translation_partial=true' "$TEST_LOG"
  node --input-type=module <<'JS'
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const read=file=>JSON.parse(readFileSync(file,'utf8'));
const {existing,verified,manual,missing,stale}=read(process.env.TEST_FIXTURE+'/expected.json');
const summary=read(process.env.UPDATE_DIR+'/summary.json');
assert.equal(summary.candidates,1);
assert.ok(summary.skipped.some(r=>r.id===manual.id&&r.reason==='TRANSLATION_ADDED'));
assert.ok(summary.skipped.some(r=>r.id===stale.id&&r.reason==='SOURCE_CHANGED'));
assert.ok(summary.unresolved.some(r=>r.id===missing.id&&r.reason==='MODEL_INCOMPLETE'));
const {entries}=read('dist/ko.json');
assert.equal(entries[existing.id].ko,'설정');
assert.equal(entries[verified.id].ko,'피해 +2');
assert.equal(entries[manual.id].ko,'피해량 +3');
assert.equal(entries[missing.id],undefined);
assert.equal(entries[stale.id],undefined);
JS
  export TRANSLATION_COMMIT="$GITHUB_SHA"
  bash "$tmp/deploy.sh"
  test "$(git show HEAD:ro-ko.user.js)" = 'unchanged installed engine'
  test "$(git show HEAD:ro-ko.meta.js)" = 'unchanged installed metadata'
  git show HEAD:ko.json > "$TEST_RELEASE/actual.json"
  git show HEAD:manifest.json > "$TEST_RELEASE/actual-manifest.json"
  git switch -q --detach "$GITHUB_SHA"
  node --input-type=module <<'JS'
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {validatePublication} from './tools/publish-data.mjs';
import {loadCatalog,mergeRecords} from './tools/records.mjs';
import {plan} from './tools/llm/update.mjs';
const read=p=>JSON.parse(readFileSync(p,'utf8'));
const release=await validatePublication({raw:readFileSync(process.env.TEST_RELEASE+'/actual.json','utf8'),manifest:read(process.env.TEST_RELEASE+'/actual-manifest.json')});
const {existing,verified,manual,missing,stale}=read(process.env.TEST_FIXTURE+'/expected.json');
assert.equal(release.entries[existing.id].ko,'설정');
assert.equal(release.entries[verified.id].ko,'피해 +2');
assert.equal(release.entries[verified.id].sourceHash,verified.sourceHash);
assert.equal(release.entries[manual.id].ko,'피해량 +3');
assert.equal(release.entries[missing.id],undefined);
assert.equal(release.entries[stale.id],undefined);
const {base,extra,decisions}=await loadCatalog();
const next=await plan(read(process.env.TEST_FIXTURE+'/game.json'),read(process.env.TEST_FIXTURE+'/wiki.json'),mergeRecords(base,extra).entries,decisions,{publishedEntries:release.entries});
assert.deepEqual(next.pending.map(x=>x.source),['Damage +4','Damage +6']);
JS
  echo "END_TO_END_PARTIAL_PUBLICATION_PASS"
)
