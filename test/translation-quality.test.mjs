import {test} from 'node:test';
import assert from 'node:assert/strict';
import {loadRecords} from '../tools/records.mjs';
import {untranslatedLatin,untranslatedForeign} from '../tools/translation-quality.mjs';
import {identify} from '../src/core.mjs';
import {plan,assemble} from '../tools/llm/update.mjs';

test('published catalog has no unexplained Latin words',async()=>{
 const {entries}=await loadRecords();
 const failures=Object.entries(entries).flatMap(([id,r])=>{
  const tokens=untranslatedForeign(r.ko);
  return tokens.length?[{id,tokens}]:[];
 });
 assert.deepEqual(failures,[]);
});
test('mixed untranslated English is rejected but intentional terms are preserved',()=>{
 assert.deepEqual(untranslatedLatin('Frost Diver 피해량 +10%'),['Frost','Diver']);
 assert.deepEqual(untranslatedLatin('「End run」 버튼'),['End','run']);
 assert.deepEqual(untranslatedLatin('Improve Concentration이 지속됩니다.'),['Improve','Concentration']);
 assert.deepEqual(untranslatedLatin('STR, INT, DEX 및 MATK +{amount}%'),[]);
 assert.deepEqual(untranslatedLatin('RO Survivors, Safari, {name}, <b>공유</b>'),[]);
 assert.deepEqual(untranslatedLatin('고블린 카드 IV / {m} ×{n} ({s})'),[]);
});
test('a model acceptance does not override the language gate',async()=>{
 const a=await identify({kind:'ui',key:'a',en:'End run'}),b=await identify({kind:'ui',key:'b',en:'Frost Diver'});
 const p=await plan({build:'one',rows:[a,b]},{build:'one',rows:[]},{});
 const result=await assemble(p,[{id:p.pending[0].id,ko:'전투 종료',status:'MODEL_VERIFIED'},{id:p.pending[1].id,ko:'Frost Diver 스킬',status:'MODEL_VERIFIED'}]);
 assert.equal(result.rows.length,1);
 assert.equal(result.rows[0].ko,'전투 종료');
 assert.equal(result.unresolved[0].reason,'UNTRANSLATED_LATIN');
});
test('memory cannot reuse an English-containing translation',async()=>{
 const a=await identify({kind:'ui',key:'a',en:'End run'}),b=await identify({kind:'news',key:'End run',en:'End run'});
 const p=await plan({build:'one',rows:[b]},{build:'one',rows:[]},{[a.id]:{sourceHash:a.sourceHash,ko:'End run 버튼',placeholders:[]}});
 assert.equal(p.reused.length,0);
 assert.equal(p.pending.length,1);
});

test('mixed foreign scripts are rejected, with only established Hanja annotations exempt',()=>{
 assert.deepEqual(untranslatedForeign('中文 채널'),['中文']);
 assert.deepEqual(untranslatedForeign('日本語 채널'),['日本語']);
 assert.ok(untranslatedForeign('친밀도: Coração').length);
 assert.ok(untranslatedForeign('스킬 피해량 バフ').length);
 assert.deepEqual(untranslatedForeign('축기(畜氣)의 신'),[]);
 assert.deepEqual(untranslatedForeign('STR +3, MATK +5%'),[]);
});
test('foreign-script results cannot pass model approval',async()=>{
 const a=await identify({kind:'ui',key:'a',en:'Chinese channel'});
 const p=await plan({build:'one',rows:[a]},{build:'one',rows:[]},{});
 const r=await assemble(p,[{id:p.pending[0].id,ko:'中文 채널',status:'MODEL_VERIFIED'}]);
 assert.equal(r.rows.length,0);
 assert.equal(r.unresolved.length,1);
});
