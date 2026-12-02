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

test('final quality gate holds a numeric error without discarding independent verified rows',async()=>{
 const a=await identify({kind:'ui',key:'quality-a',en:'Damage +2%'}),b=await identify({kind:'ui',key:'quality-b',en:'Damage +3%'});
 const p=await plan({build:'one',rows:[a,b]},{build:'one',rows:[]},{});
 const result=await assemble(p,[{id:p.pending[0].id,ko:'피해 +2%',status:'MODEL_VERIFIED'},{id:p.pending[1].id,ko:'피해 +4%',status:'MODEL_VERIFIED'}]);
 assert.deepEqual(result.rows.map(r=>r.id),[a.id]);
 assert.equal(result.unresolved[0].reason,'NUMERIC_MISMATCH');
});

test('manual import rejects an approved row with a changed numeric value',async()=>{
 const {mkdtemp,cp,writeFile,rm,readFile}=await import('node:fs/promises');
 const {join}=await import('node:path'),{tmpdir}=await import('node:os');
 const {fileURLToPath}=await import('node:url'),{spawnSync}=await import('node:child_process');
 const dir=await mkdtemp(join(tmpdir(),'ro-manual-quality-'));
 try{
  await cp(new URL('../translations/',import.meta.url),join(dir,'translations'),{recursive:true});
  const catalog=join(dir,'translations/catalog.json'),before=await readFile(catalog,'utf8');
  const row=await identify({kind:'ui',key:'quality-manual',en:'Damage +2%',ko:'피해 +3%',approved:true});
  await writeFile(join(dir,'work.json'),JSON.stringify({build:'one',rows:[row]}));
  const result=spawnSync(process.execPath,[fileURLToPath(new URL('../tools/import.mjs',import.meta.url)),join(dir,'work.json'),'9.9.9'],{cwd:dir,encoding:'utf8'});
  assert.notEqual(result.status,0);
  assert.match(result.stderr,/NUMERIC_MISMATCH/);
  assert.equal(await readFile(catalog,'utf8'),before);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('explicit glossary is enforced at final model and manual quality boundary',async()=>{
 const {translationIssue}=await import('../tools/translation-quality.mjs');
 assert.equal(translationIssue('Discovery +8%','발견 확률 +8%'),'TERM_MISMATCH');
 assert.equal(translationIssue('Discovery +8%','아이템 희귀도 +8%'),null);
 const a=await identify({kind:'ui',key:'approved-term',en:'Discovery +8%'});
 const p=await plan({build:'one',rows:[a]},{build:'one',rows:[]},{});
 assert.equal(p.pending[0].terms.Discovery,'아이템 희귀도');
 const work=await assemble(p,[{id:p.pending[0].id,ko:'발견 확률 +8%',status:'MODEL_VERIFIED'}]);
 assert.equal(work.rows.length,0);
 assert.equal(work.unresolved[0].reason,'TERM_MISMATCH');
});

test('only explicit approved terms bind quality; advisory memory cannot override or extend them',async()=>{
 const {translationIssue,requiredTerms}=await import('../tools/translation-quality.mjs');
 const {buildMemory}=await import('../tools/llm/memory.mjs');
 const label=await identify({kind:'ui',key:'haste-label',en:'Haste'});
 const memory=buildMemory({[label.id]:{sourceHash:label.sourceHash,ko:'가속',placeholders:[]}});
 assert.deepEqual(memory.terms('Haste +2'),{});
 assert.equal(memory.hints('Haste +2').Haste,'가속');
 assert.equal(translationIssue('Haste +2','신속 +2',{Haste:'가속'}),null);
 assert.equal(translationIssue('Discovery +8%','발견 확률 +8%',{'Fake Discovery phrase':'발견 확률'}),'TERM_MISMATCH');
 assert.deepEqual(requiredTerms('Ore Discovery and Discovery +8%'),{'Ore Discovery':'광석발견',Discovery:'아이템 희귀도'});
 assert.equal(translationIssue('Sword Dance and Poison Bomb','검무와 독 폭탄'),'TERM_MISMATCH');
 assert.equal(translationIssue('Sword Dance and Poison Bomb','소드 댄스와 포이즌 밤'),null);
});

test('approved player name and localized release heading preserve exact identity and date',async()=>{
 const {translationIssue}=await import('../tools/translation-quality.mjs');
 assert.equal(translationIssue("Ms008's Challenge","Ms008의 도전"),null);
 assert.equal(translationIssue("Ms008's Challenge","Ms009의 도전"),'UNTRANSLATED_LATIN');
 assert.deepEqual(untranslatedLatin('Ms008과 Ms008의 도전'),[]);
 assert.deepEqual(untranslatedLatin('NotMs008 도전'),['NotMs']);
 assert.equal(translationIssue('1.0 — December 1, 2026','1.0 — 2026년 12월 1일'),null);
 assert.equal(translationIssue('1.0 — December 1, 2026','1.0 — 2026년 11월 1일'),'NUMERIC_MISMATCH');
 assert.equal(translationIssue('Damage +2','피해 +2 및 12'),'NUMERIC_MISMATCH');
});
