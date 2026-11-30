import {test} from 'node:test';
import assert from 'node:assert/strict';
import {approvedSearch} from '../tools/llm/approved-search.mjs';
test('approved search joins hash and record ID, not unapproved or stale rows',()=>{
 const rows=[{id:'1',sourceHash:'a',en:'Deals 10% ATK damage',kind:'game'},{id:'2',sourceHash:'b',en:'Deals 20% ATK damage',kind:'game'},{id:'3',sourceHash:'c',en:'Deals 30% ATK damage',kind:'game'}];
 const memory=approvedSearch(rows,{'1':{sourceHash:'a',ko:'10% ATK 피해'},'2':{sourceHash:'stale',ko:'잘못된 번역'}});
 assert.deepEqual(memory.search('Deals 40% ATK damage','game'),[{source:rows[0].en,ko:'10% ATK 피해'}]);
 assert.deepEqual(memory.terms('Discovery +5%',{'discovery':'발견 확률'}),{Discovery:'아이템 희귀도'});
 assert.deepEqual(memory.terms('Ore Discovery',{'Ore Discovery':'광석 발견'}),{'Ore Discovery':'광석 발견'});
});
