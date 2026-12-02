import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {identify} from '../src/core.mjs';
import {plan,assemble,reconcile} from '../tools/llm/update.mjs';

const workflow=await readFile(new URL('../.github/workflows/auto-translate.yml',import.meta.url),'utf8');
const finalizer=await readFile(new URL('../tools/llm/finalize-update.sh',import.meta.url),'utf8');
const transfer=await readFile(new URL('../tools/llm/drive-transfer.sh',import.meta.url),'utf8');
const ci=await readFile(new URL('../.github/workflows/ci.yml',import.meta.url),'utf8');
const ko='검증 번역';
const record=(hash,text=ko)=>({sourceHash:hash,ko:text,placeholders:[]});

async function prepared(rows,entries={}){
 rows=await Promise.all(rows.map(identify));
 const game={build:'build-a',rows},wiki={build:'build-a',rows:[]};
 const p=await plan(game,wiki,entries);
 const verified=p.pending.map(row=>({id:row.id,ko,status:'MODEL_VERIFIED'}));
 return {game,wiki,plan:p,work:await assemble(p,verified)};
}

test('1 scheduled run translates and finalizes without manual work',()=>{
 assert.match(workflow,/cron: '0 15 \* \* \*'/);
 assert.match(workflow,/if: github\.ref == 'refs\/heads\/main'.*github\.event_name == 'schedule'/);
 assert.match(finalizer,/node tools\/llm\/update\.mjs apply-current/);
});

test('2 scheduled extraction and models do not wait for manual translation state',()=>{
 const inventory=workflow.slice(workflow.indexOf('  inventory:'),workflow.indexOf('  kaggle_primary:'));
 assert.doesNotMatch(inventory,/needs:.*manual_state/);
 assert.doesNotMatch(inventory,/state-count|find-deferred/);
});

test('3 manual translation can start while automatic models continue',()=>{
 assert.match(workflow,/manual_state:[\s\S]*startsWith\(inputs\.operation, 'manual-'\)/);
 assert.doesNotMatch(workflow.slice(0,workflow.indexOf('jobs:')),/concurrency:/);
});

test('4 automatic result publication alone defers while a manual task is active',()=>{
 assert.ok(finalizer.indexOf('manual_count')<finalizer.indexOf('extract-update.mjs'));
 assert.match(finalizer,/\[\[ "\$\(manual_count\)" == 0 \]\] \|\| defer/);
});

test('5 manual completion allows latest unchanged candidate to publish',async()=>{
 const row=await identify({kind:'ui',key:'new',en:'New'});
 const {game,wiki,work}=await prepared([{kind:'ui',key:'new',en:'New'}]);
 const result=await reconcile(work,game,wiki,{});
 assert.deepEqual(result.rows.map(x=>x.id),[row.id]);
});

test('6 partial duplicate removes only the translated item',async()=>{
 const a=await identify({kind:'ui',key:'a',en:'Alpha'}),b=await identify({kind:'ui',key:'b',en:'Beta'});
 const {game,wiki,work}=await prepared([{kind:'ui',key:'a',en:'Alpha'},{kind:'ui',key:'b',en:'Beta'}]);
 const result=await reconcile(work,game,wiki,{[a.id]:record(a.sourceHash)});
 assert.deepEqual(result.rows.map(x=>x.id),[b.id]);
 assert.equal(result.skipped[0].reason,'TRANSLATION_ADDED');
});

test('7 full duplicate produces no candidate publication',async()=>{
 assert.match(finalizer,/extract-update\.mjs .*current-game\.json" --all/);
 assert.match(finalizer,/extract-wiki\.mjs .*current-wiki\.json" --all/);
 const rows=await Promise.all([{kind:'ui',key:'a',en:'Alpha'},{kind:'ui',key:'b',en:'Beta'}].map(identify));
 const {game,wiki,work}=await prepared(rows);
 const entries=Object.fromEntries(rows.map(row=>[row.id,record(row.sourceHash)]));
 const result=await reconcile(work,game,wiki,entries);
 assert.equal(result.rows.length,0);
 assert.equal(result.skipped.length,2);
});

test('8 engine publication remains independent from translation finalization',()=>{
 assert.match(ci,/group: publish-translation-data/);
 assert.match(workflow,/group: translation-finalize/);
 assert.doesNotMatch(ci,/translation-finalize/);
});

test('9 concurrent CI is neither globally queued nor cancelled',()=>{
 assert.doesNotMatch(workflow.slice(0,workflow.indexOf('jobs:')),/concurrency:/);
 assert.equal([...workflow.matchAll(/group: translation-finalize\n\s+queue: max/g)].length,3);
});

test('10 main movement retries comparison from the new head',async()=>{
 assert.match(finalizer,/for attempt in 1 2 3/);
 assert.match(finalizer,/Main changed during final validation; retrying/);
 assert.match(finalizer,/continue/);
 assert.match(ci,/Automatic candidate is stale/);
 assert.match(finalizer,/git push origin HEAD:refs\/heads\/main/);
 assert.doesNotMatch(finalizer,/gh pr create|--force/);
 const reviewed=await readFile(new URL('../tools/llm/publish-reviewed.sh',import.meta.url),'utf8');
 assert.match(reviewed,/git push origin "\$APPROVED_SHA:refs\/heads\/main"/);
 assert.match(reviewed,/git diff --cached --quiet "\$APPROVED_SHA" -- translations\//);
});

test('11 changed game source hash rejects stale verified translation',async()=>{
 const {work}=await prepared([{kind:'ui',key:'skill',en:'Old source'}]);
 const game={build:'build-b',rows:[{kind:'ui',key:'skill',en:'New source'}]},wiki={build:'build-b',rows:[]};
 const result=await reconcile(work,game,wiki,{});
 assert.equal(result.rows.length,0);
 assert.equal(result.skipped[0].reason,'SOURCE_CHANGED');
});

test('12 abnormal manual task state expires and exact task finish does not clear peers',()=>{
 assert.match(transfer,/datetime\.timedelta\(hours=24\)/);
 assert.match(transfer,/state-finish\)[\s\S]*grep -Fxq "\$kind\/"/);
 assert.match(transfer,/state_count[\s\S]*rc purge "\$manual_root\/\$task"/);
});

test('13 waiting results do not retain GPU sessions',()=>{
 assert.match(workflow,/finish:\n\s+needs: \[inventory, kaggle_primary, adc_primary, adc_v2, adc_v3\]/);
 assert.match(workflow,/Finalization deferred/);
 const upload=transfer.slice(transfer.indexOf('if [[ "$kind" == result ]]'),transfer.indexOf('state-start)'));
 assert.ok(upload.indexOf('remote/deferred/finalization')>=0);
 assert.ok(upload.indexOf('remote/deferred/finalization')<upload.indexOf('rc copyto "$local_dir/$file"'));
 assert.match(workflow,/Seal the result for plans that do not need models/);
 assert.match(finalizer,/gh workflow run ci\.yml/);
});

test('14 completion cleans temporary data and preserves manual deletion',async()=>{
 const current=await identify({kind:'ui',key:'renamed',en:'New source'});
 const old=await identify({kind:'ui',key:'renamed',en:'Old source'});
 const baseline={[current.id]:record(old.sourceHash,'수동 이전 번역')};
 const {game,wiki,work}=await prepared([{kind:'ui',key:'renamed',en:'New source'}],baseline);
 const result=await reconcile(work,game,wiki,{});
 assert.equal(result.skipped[0].reason,'TRANSLATION_DELETED');
 assert.match(workflow,/rm -rf "\$RUNNER_TEMP\/translation-input".*"\$RUNNER_TEMP\/ro-update-llm"/);
 assert.match(transfer,/threshold=168/);
});

test('safe provider exhaustion permits independently reusable translations, but unsafe failures do not',async()=>{
 const {spawnSync}=await import('node:child_process');
 const gate=workflow.split('      - name: Require independently verified results when models were needed\n')[1].split('      - uses:',1)[0].split('        run: |\n')[1].split('\n').map(l=>l.slice(10)).join('\n');
 const run=safe=>spawnSync('bash',['-e','-c',gate],{env:{...process.env,HAS_PENDING:'true',HAS_SELECTED:'false',SAFE_EXHAUSTED:safe},encoding:'utf8'});
 assert.equal(run('true').status,0);
 assert.notEqual(run('false').status,0);
 const [a,b,c]=await Promise.all([{kind:'ui',key:'old',en:'Settings'},{kind:'wiki',key:'Settings',en:'Settings'},{kind:'ui',key:'new',en:'Damage +2'}].map(identify));
 const p=await plan({build:'one',rows:[a,c]},{build:'one',rows:[b]},{[a.id]:record(a.sourceHash,'설정')},{[a.id]:{type:'fixed',reason:'stable-label'}});
 assert.equal(p.pending.length,1);
 const result=await assemble(p,[]);
 assert.deepEqual(result.rows.map(r=>r.id),[b.id]);
 assert.equal(result.unresolved[0].reason,'MODEL_INCOMPLETE');
});
