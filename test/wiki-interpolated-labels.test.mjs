import test from 'node:test';
import assert from 'node:assert/strict';
import {createWikiTranslator,sha256,wikiTranslationLookup} from '../src/core.mjs';

test('interpolated Korean labels require a verified full wiki hash',async()=>{
  const en='Use the «To chat» button.';
  const inventory='Select the «Only new» box.';
  const multiple='Select «To chat» or «Only new».';
  const entries={
    [await sha256(en)]:'채팅하기 버튼을 사용합니다.',
    [await sha256(inventory)]:'신규만 항목을 선택합니다.',
    [await sha256(multiple)]:'채팅하기 또는 신규만을 선택합니다.'
  };
  const translate=createWikiTranslator(entries,{'To chat':'채팅하기','Only new':'신규만','Chat':'채팅하기'});
  assert.equal(await translate(en),entries[await sha256(en)]);
  assert.equal(await translate('Use the «채팅하기» button.'),entries[await sha256(en)]);
  assert.equal(await translate('Select the «신규만» box.'),entries[await sha256(inventory)]);
  assert.equal(await translate('Select «채팅하기» or «신규만».'),entries[await sha256(multiple)]);
  assert.equal(await translate('Use the «채팅하기» button twice.'),undefined);
  assert.equal(await translate('Use the 채팅하기 button.'),undefined);
});
test('direct wiki hash wins; ambiguous reverse matches are rejected',async()=>{
  const a=await sha256('Use «Chat».');
  const b=await sha256('Use «To chat».');
  const mixed=await sha256('Use «채팅하기».');
  const labels={'Chat':'채팅하기','To chat':'채팅하기'};
  assert.equal(await createWikiTranslator({[a]:'A',[b]:'B'},labels)('Use «채팅하기».'),undefined);
  assert.equal(await createWikiTranslator({[a]:'A',[b]:'B',[mixed]:'C'},labels)('Use «채팅하기».'),'C');
});

test('native full translations and unquoted interpolated labels recover approved wiki strings',async()=>{
  const sources={
    'The knight keeps every Swordsman skill.':'나이트는 검사의 모든 스킬을 유지합니다.',
    'Bash Deity':'배쉬의 신',
    'HP/s +0.5 · Max HP +25':'초당 HP 회복 +0.5 · 최대 HP +25',
    'Taunts nearby enemies.':'주변 적을 도발합니다.'
  };
  const entries=Object.fromEntries(await Promise.all(Object.entries(sources).map(async ([en,ko])=>[await sha256(en),ko])));
  const translate=createWikiTranslator(entries,{'The knight':'나이트','Swordsman':'검사','Bash':'배쉬','HP/s':'초당 HP','Max HP':'최대 HP','Taunts nearby enemies.':'주변 적을 도발합니다!'});
  assert.equal(await translate('나이트 keeps every 검사 skill.'),sources['The knight keeps every Swordsman skill.']);
  assert.equal(await translate('배쉬 Deity'),sources['Bash Deity']);
  assert.equal(await translate('초당 HP +0.5 · 최대 HP +25'),sources['HP/s +0.5 · Max HP +25']);
  assert.equal(await translate('주변 적을 도발합니다!'),sources['Taunts nearby enemies.']);
  assert.equal(await translate('배쉬 Deity twice'),undefined);
  assert.equal(await translate('초당 HP +0.6 · 최대 HP +25'),undefined);
});
test('ambiguous complete native translations do not overwrite wiki text',async()=>{
  const a=await sha256('Armor'),b=await sha256('Body armor');
  const translate=createWikiTranslator({[a]:'방어력',[b]:'갑옷'},{Armor:'갑옷','Body armor':'갑옷'});
  assert.equal(await translate('갑옷'),undefined);
});

test('numeric native templates restore original placeholder order and preserve values',async()=>{
  const source='Taunts nearby enemies. +20% damage taken for 5s.';
  const stat='★ HP/s +0.5 · +3 INT';
  const entries={[await sha256(source)]:'도발', [await sha256(stat)]:'회복 및 지능'};
  const translate=createWikiTranslator(entries,{
    'Taunts nearby enemies. +{0}% damage taken for {1}s.':'주변 적을 도발합니다. {1}초 동안 받는 피해량 +{0}%.',
    'HP/s +{0}':'초당 HP +{0}',
    '+{0} INT':'지능 +{0}'
  });
  assert.equal(await translate('주변 적을 도발합니다. 5초 동안 받는 피해량 +20%.'),'도발');
  assert.equal(await translate('★ 초당 HP +0.5 · 지능 +3'),'회복 및 지능');
  assert.equal(await translate('★ 초당 HP +0.6 · 지능 +3'),undefined);
  assert.equal(await translate('주변 적을 도발합니다. 6초 동안 받는 피해량 +20%.'),undefined);
});
test('repeated numeric placeholders and conflicting template candidates are rejected',async()=>{
  const a=await sha256('A 2 2'),b=await sha256('B 2 2');
  const translate=createWikiTranslator({[a]:'A',[b]:'B'},{'A {0} {0}':'수치 {0} 및 {0}','B {0} {0}':'수치 {0} 및 {0}'});
  assert.equal(await translate('수치 2 및 2'),undefined);
  assert.equal(await translate('수치 2 및 3'),undefined);
});

test('wiki upgrade arrows and untranslated ASCII stat abbreviations retain exact source hashes',async()=>{
  const sources={
    '+1 INT · +2 cast speed → +2 INT · +4 cast speed':'INT +1 · 캐스팅 속도 +2 → INT +2 · 캐스팅 속도 +4',
    '+1 DEX · +1% pierce chance → +2 DEX · +2% pierce chance':'DEX +1 · 관통 확률 +1% → DEX +2 · 관통 확률 +2%',
    '+2 STR · +2 INT':'STR +2 · INT +2',
    '+2 STR · +2 DEX':'STR +2 · DEX +2'
  };
  const entries=Object.fromEntries(await Promise.all(Object.entries(sources).map(async ([en,ko])=>[await sha256(en),ko])));
  const translate=createWikiTranslator(entries,{
    '+{0} cast speed':'캐스팅 속도 +{0}',
    '+{0}% pierce chance':'관통 확률 +{0}%',
    '+{0} STR':'STR +{0}'
  });
  assert.equal(await translate('+1 INT · 캐스팅 속도 +2 → +2 INT · 캐스팅 속도 +4'),Object.values(sources)[0]);
  assert.equal(await translate('+1 DEX · 관통 확률 +1% → +2 DEX · 관통 확률 +2%'),Object.values(sources)[1]);
  assert.equal(await translate('STR +2 · +2 INT'),Object.values(sources)[2]);
  assert.equal(await translate('STR +2 · +2 DEX'),Object.values(sources)[3]);
  assert.equal(await translate('STR +3 · +2 INT'),undefined);
});

test('verified rendered jeweler hash resolves to the canonical wiki translation',()=>{
  const source='056a42c9cf0836c857d58c3e0d4a4c3ccdb757daf65e2167ffe457370b48d9df';
  const rendered='c83b22f103a9c101db381cc43ba7df361f0d118d6aec173b8da23032a894abb6';
  const pack=ko=>({entries:{jewel:{scope:'wiki',sourceHash:source,ko}}});
  assert.equal(wikiTranslationLookup(pack('보석상 설명'))[rendered],'보석상 설명');
  assert.equal(wikiTranslationLookup(pack('수정한 보석상 설명'))[rendered],'수정한 보석상 설명');
  assert.equal(wikiTranslationLookup({entries:{}})[rendered],undefined);
  assert.equal(wikiTranslationLookup({entries:{other:{scope:'game',sourceHash:source,ko:'게임'}}})[rendered],undefined);
  const direct=pack('보석상 설명');
  direct.entries.exact={scope:'wiki',sourceHash:rendered,ko:'정확한 원문'};
  assert.equal(wikiTranslationLookup(direct)[rendered],'정확한 원문');
});
