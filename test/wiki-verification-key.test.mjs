import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {wikiRuntimeKey,wikiRecordKey} from '../tools/wiki-verification-key.mjs';
const [browser,session,pkg,workflow]=await Promise.all(['src/browser.mjs','src/session.mjs','package.json','.github/workflows/extract-wiki.yml'].map(path=>readFile(new URL('../'+path,import.meta.url),'utf8')));
const key=wikiRuntimeKey(browser,session,pkg);
test('UI position, status text and engine version do not invalidate wiki cache',()=>{
  const uiMarker='// Keep status presentation separate from the translation session.';
  const labelMarker='export const ENGINE_UPDATE_LABEL=';
  assert.ok(browser.includes(uiMarker));
  assert.ok(session.includes(labelMarker));
  assert.equal(wikiRuntimeKey(browser.replace(uiMarker,uiMarker+'\n// presentation change'),session.replace(labelMarker,labelMarker+' /* label edit */ '),JSON.stringify({...JSON.parse(pkg),version:'99.0.0'})),key);
});
test('translation runtime, build configuration and unknown boundaries invalidate wiki cache',()=>{
  assert.notEqual(wikiRuntimeKey(browser+'\n// runtime edit',session,pkg),key);
  assert.notEqual(wikiRuntimeKey(browser,session.replace('async function poll(){','async function poll(){ /* changed */'),pkg),key);
  assert.notEqual(wikiRuntimeKey(browser,session,JSON.stringify({...JSON.parse(pkg),scripts:{test:'changed'}})),key);
  assert.notEqual(wikiRuntimeKey(browser.replace('// Keep status presentation separate from the translation session.','// moved boundary'),session,pkg),key);
});
test('standalone wiki checks run only for explicit dispatch or relevant code changes',()=>{
  const triggers=workflow.slice(workflow.indexOf('\non:'),workflow.indexOf('\npermissions:'));
  const push=triggers.slice(triggers.indexOf('  push:'),triggers.indexOf('  pull_request:'));
  const paths=[...push.matchAll(/^\s+- '([^']+)'$/gm)].map(m=>m[1]);
  assert.deepEqual(paths.sort(),[
    'tools/extract-wiki.mjs','tools/wiki-scan-retry.mjs','src/core.mjs','src/language-adapter.mjs','src/browser.mjs','tools/llm/extract-update.mjs',
    'tools/records.mjs','tools/build.mjs','tools/wiki-verification-key.mjs'
  ].sort());
  assert.doesNotMatch(triggers,/^\s+schedule:/m);
  assert.match(triggers,/workflow_dispatch:/);
  assert.match(workflow,/inputs\.task == 'wiki'/);
});
test('automatic translation owns the sole daily scan and never chains after PR merge or wiki verification',async()=>{
  const auto=await readFile(new URL('../.github/workflows/auto-translate.yml',import.meta.url),'utf8');
  const finalizer=await readFile(new URL('../tools/llm/finalize-update.sh',import.meta.url),'utf8');
  const triggers=auto.slice(auto.indexOf('\non:'),auto.indexOf('\npermissions:'));
  assert.deepEqual([...triggers.matchAll(/cron: '([^']+)'/g)].map(m=>m[1]),['0 15 * * *']);
  assert.doesNotMatch(triggers,/^\s+(workflow_run|pull_request_target):/m);
  const inventory=auto.slice(auto.indexOf('  inventory:\n'),auto.indexOf('  kaggle_primary:\n'));
  const guard=inventory.match(/^    if: (.+)$/m)?.[1];
  assert.ok(guard);
  assert.match(guard,/github\.event_name == 'schedule'/);
  assert.match(guard,/github\.event_name == 'workflow_dispatch'/);
  assert.match(guard,/github\.event_name == 'push' && \(startsWith\(github\.event\.head_commit\.message, 'Recover verified translation:'\) \|\| startsWith\(github\.event\.head_commit\.message, 'Run automatic translation:'\)\)/);
  assert.equal([...inventory.matchAll(/node tools\/extract-wiki\.mjs --output/g)].length,1);
  assert.match(finalizer,/node tools\/extract-wiki\.mjs --verify/);
  assert.doesNotMatch(auto,/^\s+fi\s+':\(exclude\)/m);
});

test('wiki verification depends on the runtime pack rather than management-only state',()=>{
 const pack={schema:1,version:'1.0.0',gameBuild:'old',entries:{abc:{sourceHash:'old',ko:'피해'}}};
 assert.equal(wikiRecordKey(pack),wikiRecordKey({...pack,version:'1.0.1',reviewHolds:{abc:{attempts:['1']}}}));
 assert.notEqual(wikiRecordKey(pack),wikiRecordKey({...pack,entries:{abc:{sourceHash:'old',ko:'피해량'}}}));
 assert.notEqual(wikiRecordKey(pack),wikiRecordKey({...pack,gameBuild:'new'}));
});
