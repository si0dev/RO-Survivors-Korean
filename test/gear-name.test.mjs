import test from 'node:test';
import assert from 'node:assert/strict';
import {createGearNameTranslator,isGearNameElement} from '../src/language-adapter.mjs';
import {buildScanDictionary} from '../src/browser.mjs';
import {identify,extractSnapshot} from '../src/core.mjs';
import {loadRecords} from '../tools/records.mjs';

test('inventory gear composition uses verified names and preserves refine and unknown affixes',async()=>{
  const rows=await Promise.all(['Adventurer Suit','Sword','Sword Mace','Tidal Shoes','of Strength'].map(key=>identify({kind:'name',key,en:key})));
  const ko=['어드밴쳐러 슈츠','소드','소드 메이스','타이달 슈즈','힘의'];
  const entries=Object.fromEntries(rows.map((r,i)=>[r.id,{sourceHash:r.sourceHash,ko:ko[i],placeholders:[]}]));
  const scan=buildScanDictionary(rows,[],{entries});
  const translate=createGearNameTranslator(scan.nameDictionary);
  assert.equal(translate('Adventurer Suit of Strength'),'힘의 어드밴쳐러 슈츠');
  assert.equal(translate('+7 Sword Mace of Strength'),'+7 힘의 소드 메이스');
  assert.equal(translate('  +9 Tidal Shoes Unknown affix  '),'  +9 타이달 슈즈 Unknown affix  ');
  assert.equal(translate('Sword'),'소드');
  assert.equal(translate('+7 Sword of Strength [2]',true),'+7 힘의 소드 [2]');
  assert.equal(translate('Sword Unknown affix',true),'Sword Unknown affix');
  assert.equal(translate('Sword of Strength',true),'힘의 소드');
  assert.equal(translate('Swordfish Unknown affix'),'Swordfish Unknown affix');
  assert.equal(translate('+7 힘의 소드 메이스'),'+7 힘의 소드 메이스');
  assert.equal(translate('Unknown item of Power'),'Unknown item of Power');
});
test('name lookup excludes UI records and source hash mismatches',async()=>{
  const rows=await Promise.all([{kind:'name',key:'Sword',en:'Sword'},{kind:'ui',key:'Status',en:'Status'},{kind:'name',key:'Changed',en:'Changed'}].map(identify));
  const entries=Object.fromEntries(rows.map(r=>[r.id,{sourceHash:r.key==='Changed'?'old':r.sourceHash,ko:'번역',placeholders:[]}]));
  const scan=buildScanDictionary(rows,[],{entries});
  assert.deepEqual({...scan.nameDictionary},{Sword:'번역'});
});
test('composite name matching is restricted to inventory, gear details and item tooltip name elements',()=>{
  const selector='#cp-inventory [data-uid], .eq-name, .tip-item > div > b';
  assert.equal(isGearNameElement({closest:s=>s===selector?{}:null}),true);
  assert.equal(isGearNameElement({closest:()=>null}),false);
  assert.equal(isGearNameElement(null),false);
});

test('all six actual stat affixes are extracted and present in approved records',async()=>{
  const expected={'of Strength':'힘의','of Agility':'민첩의','of Vitality':'체력의','of Intelligence':'지능의','of Dexterity':'손재주의','of Luck':'행운의'};
  const map=JSON.stringify(Object.fromEntries(Array.from({length:100},(_,i)=>['k'+i,'v'+i])));
  const fixture='// RO Survivors Build 1234567\n'+['en','zh','pt','ja'].map(k=>'const '+k+'='+map+','+k+'Names='+map+';').join('\n')+'\nconst languages={es:null,en:en,"zh-TW":zh,"pt-BR":pt,ja:ja};';
  const affixes='const stats={'+Object.keys(expected).map((key,i)=>['str','agi','vit','int','dex','luk'][i]+':{bonus:x,suffix:'+JSON.stringify(key)+'}').join(',')+'};';
  const snapshot=extractSnapshot([{url:'https://example.test/main.js',content:fixture},{url:'https://example.test/shared.js',content:affixes}]);
  const rows=await Promise.all(snapshot.rows.filter(r=>Object.hasOwn(expected,r.key)).map(identify));
  assert.equal(rows.length,6);
  const pack=await loadRecords();
  const scan=buildScanDictionary(rows,[],pack);
  assert.deepEqual({...scan.nameDictionary},expected);
  const translate=createGearNameTranslator({...scan.nameDictionary,Sword:'소드'});
  for(const [en,ko] of Object.entries(expected)){
    assert.equal(translate('Sword '+en),ko+' 소드');
    assert.equal(translate('+10 Sword '+en),'+10 '+ko+' 소드');
  }
});


test('pet descriptions translate verified interpolated names without changing other screens',async()=>{
 const {createPetTextTranslator}=await import('../src/language-adapter.mjs');
 const tr=createPetTextTranslator({Poring:'포링','Mastering':'마스터링','Poporing':'포포링'},{'Prontera Field':'프론테라 필드'});
 const pet={closest:s=>s==='#cp-pet-detail',matches:()=>false};
 const other={closest:()=>false,matches:()=>false};
 assert.equal(tr('알은 Poring에서 드롭됩니다(Prontera Field).',pet),'알은 포링에서 드롭됩니다(프론테라 필드).');
 assert.equal(tr('Poring에서 진화: Poring이 절친함 단계이고 Mastering을(를) 5회 처치해야 합니다.',pet),'포링에서 진화: 포링이 절친함 단계이고 마스터링을(를) 5회 처치해야 합니다.');
 assert.equal(tr('알은 Poporing에서 드롭됩니다.',pet),'알은 포포링에서 드롭됩니다.');
 assert.equal(tr('알은 Poring에서 드롭됩니다.',other),'알은 Poring에서 드롭됩니다.');
 assert.equal(tr('PoringXYZ에서 드롭됩니다.',pet),'PoringXYZ에서 드롭됩니다.');
 assert.equal(tr('· Cordial 750',pet),'· 친밀함 750');
 const tier={...pet,matches:s=>s==='b',parentElement:{matches:s=>s==='.muted',textContent:'친밀도: 무속성'}};
 assert.equal(tr('무속성',tier),'보통');
 assert.equal(tr('무속성',pet),'무속성');
});

test('approved composed messages localize game-object slots without touching player names',async()=>{
 const {createComposedTextTranslator}=await import('../src/language-adapter.mjs');
 const tr=createComposedTextTranslator({
  'drop':'알은 {m}에서 드롭됩니다({where}).',
  'evolve':'{pet}에서 진화: {pet}이 절친함 단계이고 {m}을(를) {n}회 처치해야 합니다.',
  'skill':'{skill} 피해량 +{n}%',
  'player':'{name} 님이 접속했습니다.',
  'Prontera Field':'프론테라 필드'
 },{Poring:'포링',Mastering:'마스터링','Fire Bolt':'화이어 볼트'});
 assert.equal(tr('알은 Poring에서 드롭됩니다(Prontera Field).'),'알은 포링에서 드롭됩니다(프론테라 필드).');
 assert.equal(tr('Poring에서 진화: Poring이 절친함 단계이고 Mastering을(를) 5회 처치해야 합니다.'),'포링에서 진화: 포링이 절친함 단계이고 마스터링을(를) 5회 처치해야 합니다.');
 assert.equal(tr('Fire Bolt 피해량 +10%'),'화이어 볼트 피해량 +10%');
 assert.equal(tr('Poring 님이 접속했습니다.'),'Poring 님이 접속했습니다.');
 assert.equal(tr('알은 PoringXYZ에서 드롭됩니다(Unknown).'),'알은 PoringXYZ에서 드롭됩니다(Unknown).');
 assert.equal(tr('Poring에서 진화: Mastering이 절친함 단계이고 Mastering을(를) 5회 처치해야 합니다.'),'Poring에서 진화: Mastering이 절친함 단계이고 Mastering을(를) 5회 처치해야 합니다.');
});
