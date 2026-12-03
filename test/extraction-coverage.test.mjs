import test from 'node:test';
import assert from 'node:assert/strict';
import {extractSnapshot,extractInlineTranslations,identify,worklist,compare} from '../src/core.mjs';
import {buildScanDictionary,collectGameModules} from '../src/browser.mjs';

test('all recognized language maps and cross-module names are extracted',()=>{
 const table=prefix=>{
  const map=JSON.stringify(Object.fromEntries(Array.from({length:100},(_,i)=>[prefix+'k'+i,prefix+'v'+i])));
  return ['en','zh','pt','ja'].map(k=>'const '+k+'='+map+','+k+'Names='+map+';').join('\n')+'\nconst languages={es:null,en:en,"zh-TW":zh,"pt-BR":pt,ja:ja};const fallback={es:null,en:null,"zh-TW":en,"pt-BR":en,ja:en};';
 };
 const s=extractSnapshot([{url:'https://example.test/build/main.js',content:'// RO Survivors Build 1234567\n'+table('a')},{url:'https://example.test/build/second.js',content:table('b')},{url:'https://example.test/build/other.js',content:'spawn({id:"npc",name:"Extra actor"})'}]);
 assert.equal(s.tableCount,2);
 assert.ok(s.rows.some(r=>r.kind==='ui'&&r.key==='ak0'));
 assert.ok(s.rows.some(r=>r.kind==='ui'&&r.key==='bk0'));
 assert.ok(s.rows.some(r=>r.kind==='name'&&r.key==='Extra actor'));
});
test('recursive module traversal includes lazy imports and terminates cycles',async()=>{
 const base='https://example.test/build/';
 const modules={'main.js':'import "./a.js"; import("./lazy.js");','a.js':'export {x} from "./b.js";','b.js':'import "./a.js";','lazy.js':'import "https://other.test/build/foreign.js";'};
 const seen=[];
 const rows=await collectGameModules({url:base+'main.js'},async url=>{seen.push(url);return modules[url.slice(base.length)];});
 assert.equal(rows.length,4);
 assert.equal(new Set(seen).size,4);
 assert.ok(seen.includes(base+'b.js'));
 assert.ok(seen.includes(base+'lazy.js'));
});
test('inline locale objects and calls are identified without executing game code',()=>{
 const source='const a={es:"Hola",en:"Hello","zh-TW":"你好"}; S("Prueba","Test","測試","Teste","テスト"); f("a","b","c","d","e");';
 assert.deepEqual(extractInlineTranslations(source),[{kind:'ui',key:'Hola',en:'Hello'},{kind:'ui',key:'Prueba',en:'Test'}]);
});
test('inline source reuse is exact and unambiguous, with contextual keys taking precedence',async()=>{
 const row=await identify({kind:'inline',key:'Hello',en:'Hello',aliases:['Hola']});
 const ui=await identify({kind:'ui',key:'Hola',en:'Greeting'});
 const approval={sourceHash:row.sourceHash,ko:'안녕하세요'};
 const records={old:approval,[ui.id]:{sourceHash:ui.sourceHash,ko:'인사'}};
 assert.equal((await worklist({rows:[row]},records))[0].status,'translated');
 const result=buildScanDictionary([row,ui],[],{entries:records});
 assert.equal(result.dictionary.Hello,'안녕하세요');
 assert.equal(result.dictionary.Hola,'인사');
 assert.equal(compare([row],{...records,conflict:{...approval,ko:'안녕'}}).missing,1);
 assert.equal((await worklist({rows:[row]},{...records,[row.id]:{sourceHash:'old',ko:'이전'}}))[0].status,'changed');
});

test('language names can be the next standalone const in a readable chunk',()=>{
 const map=prefix=>JSON.stringify(Object.fromEntries(Array.from({length:100},(_,i)=>[prefix+i,'Value '+i])));
 const code='// RO Survivors Build 1234567\n'
  +['enMap','zhMap','ptMap','jaMap'].map(k=>'const '+k+' = '+map('label')+';\nconst '+k+'Names = '+map('name')+';').join('\n')
  +'\nconst tables={es:null,en:enMap,"zh-TW":zhMap,"pt-BR":ptMap,ja:jaMap};';
 const {rows}=extractSnapshot([{url:'https://rag-suvivor.onrender.com/chunks/main-test.js',content:code}]);
 assert.equal(rows.filter(r=>r.kind==='ui').length,100);
 assert.equal(rows.filter(r=>r.kind==='name').length,100);
});
