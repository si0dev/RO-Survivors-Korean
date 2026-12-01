import test from 'node:test';
import assert from 'node:assert/strict';
import {retryWikiScan,wikiFailureCode} from '../tools/wiki-scan-retry.mjs';
const timeout=()=>Object.assign(new Error('private page text and selector'),{name:'TimeoutError'});
test('transient wiki timeout starts one fresh scan and never returns a partial inventory',async()=>{
 const logs=[];let calls=0;
 const value=await retryWikiScan('en',async mark=>{
  calls++;mark('tab',17,2);
  if(calls===1)throw timeout();
  return {complete:true};
 },{log:s=>logs.push(s)});
 assert.deepEqual(value,{complete:true});assert.equal(calls,2);
 assert.deepEqual(JSON.parse(logs[0].slice('WIKI_SCAN_FAILURE '.length)),{language:'en',attempt:1,stage:'tab',category:17,depth:2,code:'TIMEOUT',retry:true});
 assert.doesNotMatch(logs.join(' '),/private page text|selector/);
});
test('permanent structure and translation failures never retry or report success',async()=>{
 for(const [message,code] of [['Incomplete wiki coverage','COVERAGE'],['Wiki application verification failed','TRANSLATION_MISMATCH'],['Ambiguous wiki tab: private source','STRUCTURE']]){
  let calls=0;const logs=[];const error=new Error(message);
  await assert.rejects(retryWikiScan('ko',async()=>{calls++;throw error;},{log:s=>logs.push(s)}),e=>e===error);
  assert.equal(calls,1);assert.equal(wikiFailureCode(error),code);assert.match(logs[0],/"retry":false/);assert.doesNotMatch(logs[0],/private source/);
 }
});
test('repeated timeout fails after exactly two attempts',async()=>{
 let calls=0;const logs=[];
 await assert.rejects(retryWikiScan('en',async()=>{calls++;throw timeout();},{log:s=>logs.push(s)}),{name:'TimeoutError'});
 assert.equal(calls,2);assert.equal(logs.length,2);assert.match(logs[1],/"retry":false/);
});
test('known network failures retry, unknown errors fail closed',async()=>{
 assert.equal(wikiFailureCode(new Error('page.goto: net::ERR_CONNECTION_RESET at private url')),'NETWORK');
 assert.equal(wikiFailureCode(new Error('private raw source')),'UNKNOWN');
 let calls=0;
 await assert.rejects(retryWikiScan('en',async()=>{calls++;throw Error('private raw source');},{log:()=>{}}));
 assert.equal(calls,1);
});
