import test from 'node:test';
import assert from 'node:assert/strict';
import {preparePublication} from '../tools/publish-data.mjs';
import {sha256} from '../src/core.mjs';
const id='a'.repeat(64),entry=ko=>({sourceHash:'b'.repeat(64),ko,placeholders:[]});
const pack={schema:1,version:'0.3.19',gameBuild:'old',entries:{[id]:entry('기존')}};
test('publish only data changes, advance version automatically and verify hash',async()=>{
 const first=await preparePublication(pack);
 assert.equal(first.manifest.translationVersion,'0.4.0');
 assert.equal(first.manifest.translationHash,await sha256(first.raw));
 const same=await preparePublication({...pack,version:'0.3.20'},first);
 assert.equal(same.changed,false);
 assert.equal(same.raw,first.raw);
 const next=await preparePublication({...pack,entries:{[id]:entry('수정')}},first);
 assert.equal(next.manifest.translationVersion,'0.4.1');
 assert.equal(JSON.parse(next.raw).entries[id].ko,'수정');
 assert.equal(next.manifest.translationHash,await sha256(next.raw));
 const third=await preparePublication({...pack,gameBuild:'new'},next);
 assert.equal(third.manifest.translationVersion,'0.4.2');
});
test('reject corrupt previous data and accidental loss of records',async()=>{
 const first=await preparePublication(pack);
 await assert.rejects(()=>preparePublication(pack,{...first,raw:first.raw+' '}),/Invalid previous/);
 await assert.rejects(()=>preparePublication({...pack,entries:{}},first),/Unapproved translation removal/);
});

test('only explicitly retired IDs with matching old source hashes may be removed',async()=>{
 const first=await preparePublication(pack);
 const replacement={...pack,entries:{['c'.repeat(64)]:entry('추가')}};
 await assert.rejects(()=>preparePublication(replacement,first),/Unapproved translation removal/);
 await assert.rejects(()=>preparePublication(replacement,first,{[id]:'d'.repeat(64)}),/Unapproved translation removal/);
 const result=await preparePublication(replacement,first,{[id]:pack.entries[id].sourceHash});
 assert.equal(result.changed,true);
 assert.deepEqual(JSON.parse(result.raw).entries,replacement.entries);
});

test('retiring an old fallback dictionary republishes identical verified records',async()=>{
 const first=await preparePublication({...pack,legacy:{old:'이전 번역'}});
 const next=await preparePublication(pack,first);
 assert.equal(next.changed,true);
 assert.equal(next.manifest.translationVersion,'0.4.1');
 assert.deepEqual(JSON.parse(next.raw).entries,pack.entries);
 assert.equal(Object.hasOwn(JSON.parse(next.raw),'legacy'),false);
 assert.equal((await preparePublication(pack,next)).changed,false);
});

test('repository migration advances the publication version even when data is unchanged',async()=>{
 const first=await preparePublication(pack);
 const migrated=await preparePublication(pack,first,{},'0.4.20');
 assert.equal(migrated.changed,true);
 assert.equal(migrated.manifest.translationVersion,'0.4.20');
 assert.equal(migrated.manifest.translationHash,await sha256(migrated.raw));
 assert.deepEqual(JSON.parse(migrated.raw).entries,pack.entries);
 assert.equal((await preparePublication(pack,migrated,{},'0.4.20')).changed,false);
 const next=await preparePublication({...pack,entries:{[id]:entry('수정')}},migrated,{},'0.4.20');
 assert.equal(next.manifest.translationVersion,'0.4.21');
});

test('reject a previous manifest that identifies a different game build',async()=>{
 const first=await preparePublication(pack);
 await assert.rejects(()=>preparePublication(pack,{...first,manifest:{...first.manifest,gameBuild:'different'}}),/Invalid previous publication/);
});
test('rollback restores validated translations with a forward publication version',async()=>{
 const first=await preparePublication(pack);
 const changed=await preparePublication({...pack,entries:{[id]:entry('수정')}},first);
 const restored=await preparePublication(pack,changed);
 assert.equal(restored.changed,true);
 assert.equal(restored.manifest.translationVersion,'0.4.2');
 assert.equal(restored.manifest.translationHash,await sha256(restored.raw));
 assert.deepEqual(JSON.parse(restored.raw).entries,pack.entries);
});

test('manual publication checks changed records against current independent game and wiki sources',async()=>{
 const {changedRecords,verifyCurrentRecords}=await import('../tools/verify-current-records.mjs');
 const {identify}=await import('../src/core.mjs');
 const [game,wiki,old,changed]=await Promise.all([
  identify({kind:'ui',key:'live-manual',en:'Damage +2'}),
  identify({kind:'wiki',key:'New label',en:'New label'}),
  identify({kind:'ui',key:'legacy',en:'Retired label'}),
  identify({kind:'ui',key:'live-manual',en:'Damage +3'})
 ]);
 const record=(r,ko)=>({sourceHash:r.sourceHash,ko,placeholders:[],...(r.kind==='wiki'?{scope:'wiki'}:{})});
 const before={entries:{[old.id]:record(old,'이전 항목'),[game.id]:record(game,'피해 +2')}};
 const after={entries:{...before.entries,[game.id]:record(game,'피해량 +2'),[wiki.id]:record(wiki,'새 항목')}};
 const rows=changedRecords(before,after);
 assert.deepEqual(rows.map(r=>r.id),[game.id,wiki.id]);
 const g={build:'current',rows:[game]},w={build:'current',rows:[wiki]};
 await verifyCurrentRecords(rows,g,w);
 await assert.rejects(()=>verifyCurrentRecords(rows,{build:'current',rows:[changed]},w),/SOURCE_CHANGED/);
 await assert.rejects(()=>verifyCurrentRecords(rows,g,{build:'current',rows:[]}),/SOURCE_NOT_OBSERVED/);
 await assert.rejects(()=>verifyCurrentRecords(rows,g,{...w,build:'different'}),/SOURCE_BUILD_MISMATCH/);
 await assert.rejects(()=>verifyCurrentRecords(changedRecords(before,{entries:{...before.entries,[game.id]:record(game,'피해 +9')}}),g,w),/NUMERIC_MISMATCH/);
 assert.deepEqual(changedRecords(before,{...before,version:'9.9.9'}),[]);
});
