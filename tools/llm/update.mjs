import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {identify,placeholders,approvedSourceIndex,resolvedRecord,wikiTranslationLookup} from '../../src/core.mjs';
import {loadCatalog,mergeRecords,saveParts} from '../records.mjs';
import {buildMemory} from './memory.mjs';
import {translationIssue,untranslatedForeign} from '../translation-quality.mjs';
import {validatePublication,preparePublication} from '../publish-data.mjs';
const read=async p=>JSON.parse(await readFile(p,'utf8'));
const write=async(p,v)=>writeFile(p,JSON.stringify(v,null,2)+'\n',{mode:0o600});
const recordHash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
const REVIEW_LIMIT=2;
const hashPattern=/^[a-f0-9]{64}$/;
const attemptPattern=/^[1-9][0-9]*$/;
function validateReviewState(state){
 if(!state||typeof state!=='object'||Array.isArray(state))throw Error('INVALID_REVIEW_STATE');
 for(const [id,item] of Object.entries(state)){
  if(!hashPattern.test(id)||!item||Object.keys(item).sort().join(',')!=='attempts,sourceHash'||!hashPattern.test(item.sourceHash)||!Array.isArray(item.attempts)||item.attempts.length<1||item.attempts.length>REVIEW_LIMIT||new Set(item.attempts).size!==item.attempts.length||item.attempts.some(a=>typeof a!=='string'||!attemptPattern.test(a)))throw Error('INVALID_REVIEW_STATE');
 }
 return state;
}
export function advanceReviewState(previous,plan,work){
 const state={...validateReviewState(previous)},attempt=plan.attempt;
 if(!attempt)return {state,manualReview:0};
 if(typeof attempt!=='string'||!attemptPattern.test(attempt))throw Error('INVALID_REVIEW_ATTEMPT');
 let manualReview=0;
 for(const row of work.rows)delete state[row.id];
 for(const {id,sourceHash} of work.failures??[]){
  const prior=state[id]?.sourceHash===sourceHash?state[id].attempts:[];
  if(prior.includes(attempt)||prior.length>=REVIEW_LIMIT)continue;
  const attempts=[...prior,attempt];
  state[id]={sourceHash,attempts};
  if(attempts.length===REVIEW_LIMIT)manualReview++;
 }
 return {state:validateReviewState(state),manualReview};
}
export async function plan(game,wiki,entries,decisions={},{limit=200,publishedEntries,retired={},reviewHolds={},attempt=null,retained=[],publicationRequired=false}={}){
 if(!Number.isSafeInteger(limit)||limit<1)throw Error('INVALID_TRANSLATION_LIMIT');
 validateReviewState(reviewHolds);
 if(attempt!==null&&(typeof attempt!=='string'||!attemptPattern.test(attempt)))throw Error('INVALID_REVIEW_ATTEMPT');
 if(!game.build||game.build!==wiki.build)throw Error('SOURCE_BUILD_MISMATCH');
 const memory=buildMemory(entries,decisions),seen=new Map(),rows=[],pending=[],reused=[],deferred=[];
 const deployment={pending:[],conflicts:[]};
 if(!Array.isArray(retained))throw Error('INVALID_RETAINED_RESULTS');
 const retainedById=new Map();
 for(const item of retained){
  if(!item||!hashPattern.test(item.id)||!hashPattern.test(item.sourceHash)||(item.status==='REVIEW_REQUIRED'?Object.hasOwn(item,'ko'):typeof item.ko!=='string'))throw Error('INVALID_RETAINED_RESULTS');
  if(!retainedById.has(item.id))retainedById.set(item.id,[]);
  retainedById.get(item.id).push(item);
 }
 const managedIndex=approvedSourceIndex(entries),releasedIndex=approvedSourceIndex(publishedEntries??{});
 const managedWiki=wikiTranslationLookup({entries}),releasedWiki=wikiTranslationLookup({entries:publishedEntries??{}});
 function current(row,records,index,wiki){
  if(row.kind==='wiki')return wiki[row.sourceHash]??null;
  const record=resolvedRecord(row,records,index);
  return record?.sourceHash===row.sourceHash?record.ko:null;
 }
 const managed=row=>current(row,entries,managedIndex,managedWiki);
 const released=row=>current(row,publishedEntries??{},releasedIndex,releasedWiki);
 const observed=new Map(),diagnostics=[];
 for(const row of [...(game.observed??game.rows),...(wiki.observed??wiki.rows)]){
  if(!hashPattern.test(row.id)||!hashPattern.test(row.sourceHash))throw Error('INVALID_OBSERVED_SOURCE');
  if(observed.has(row.id)&&observed.get(row.id).sourceHash!==row.sourceHash)throw Error('SOURCE_CONFLICT');
  observed.set(row.id,row);
 }
 for(const {id,sourceHash,kind} of observed.values()){
  const row={id,sourceHash,kind},m=managed(row),p=released(row);
  if(m!==null&&untranslatedForeign(m).length)diagnostics.push({...row,reason:'MIXED_TRANSLATION',origin:'management'});
  else if(p!==null&&untranslatedForeign(p).length)diagnostics.push({...row,reason:'MIXED_TRANSLATION',origin:'publication'});
  else if(m===null&&entries[id]&&entries[id].sourceHash!==sourceHash)diagnostics.push({...row,reason:'SOURCE_CHANGED'});
  else if(m===null&&p===null&&retired[id]!==sourceHash)diagnostics.push({...row,reason:'MISSING_TRANSLATION'});
  if(publishedEntries!==undefined){
   if(m!==null&&m!==p)deployment.pending.push(row);
   else if(m===null&&p!==null&&retired[id]!==sourceHash)deployment.conflicts.push(row);
  }
 }
 // Unobserved is deliberately not "deleted": a scan cannot prove deletion.
 if(Array.isArray(game.observed)&&Array.isArray(wiki.observed)){
  const wikiHashes=new Set(wiki.observed.map(r=>r.sourceHash));
  for(const [id,record] of Object.entries(entries)){
   if(!observed.has(id)&&!(record.scope==='wiki'&&wikiHashes.has(record.sourceHash)))diagnostics.push({id,sourceHash:record.sourceHash,reason:'SOURCE_NOT_OBSERVED'});
  }
 }
 for(const row of [...game.rows,...wiki.rows]){
  const r=await identify(row);
  if(row.id!==r.id||row.sourceHash!==r.sourceHash)throw Error('SOURCE_ID_MISMATCH');
  if(seen.has(r.id)){
   if(seen.get(r.id)!==r.sourceHash)throw Error('SOURCE_CONFLICT');
   continue;
  }
  seen.set(r.id,r.sourceHash);
  if(entries[r.id]?.sourceHash===r.sourceHash||(publishedEntries!==undefined&&managed(r)!==null))continue;
  const source=r.en??r.key;
  if(typeof source!=='string'||!source.trim())throw Error('EMPTY_SOURCE');
  const id=String(rows.length+1);
  const existing=entries[r.id];
  const baseline=existing?{recordHash:recordHash(existing)}:null;
  rows.push({id,record:{kind:r.kind,key:r.key,en:r.en,sourceHash:r.sourceHash,id:r.id,baseline}});
  const exact=memory.lookupReusable(source,r.kind);
  if(retired[r.id]===r.sourceHash){
   deferred.push({id,status:'RETIRED_SOURCE'});
  }else if(publishedEntries!==undefined&&released(r)!==null){
   deferred.push({id,status:'DEPLOYED_SOURCE_CONFLICT'});
  }else if((retainedById.get(r.id)??[]).some(candidate=>candidate.sourceHash===r.sourceHash&&JSON.stringify(candidate.baseline)===JSON.stringify(baseline)&&candidate.status!=='REVIEW_REQUIRED'&&!translationIssue(source,candidate.ko,memory.terms(source)))){
   deferred.push({id,status:'VERIFIED_AWAITING_FINALIZATION'});
  }else if((retainedById.get(r.id)??[]).some(candidate=>candidate.sourceHash===r.sourceHash&&JSON.stringify(candidate.baseline)===JSON.stringify(baseline)&&candidate.status==='REVIEW_REQUIRED')){
   deferred.push({id,status:'REVIEW_AWAITING_FINALIZATION'});
  }else if(exact!==null&&!translationIssue(source,exact,memory.terms(source))){
   reused.push({id,ko:exact,status:'APPROVED_MEMORY'});
  }else if(source==='1M'){
   deferred.push({id,status:'NUMERIC_SHORTHAND'});
  }else if(source.length>1200||/[\r\n]/.test(source)||reviewHolds[r.id]?.sourceHash===r.sourceHash&&reviewHolds[r.id].attempts.length>=REVIEW_LIMIT){
   deferred.push({id,status:'MANUAL_REVIEW'});
  }else if(pending.length>=limit){
   deferred.push({id,status:'BATCH_LIMIT'});
  }else{
   const context=r.kind==='wiki'?'wiki visible text':r.kind==='news'?'game patch notes':r.kind==='name'?'game item, monster or skill name':'game/talent language table';
   pending.push({id,source,context,terms:memory.terms(source)});
  }
 }
 return {build:game.build,rows,pending,reused,deferred,deployment,diagnostics,attempt,needsFinalization:pending.length>0||reused.length>0||publicationRequired};
}
export async function assemble(plan,verified){
 const expected=new Set(plan.pending.map(r=>r.id));
 if(!Array.isArray(verified)||new Set(verified.map(r=>r?.id)).size!==verified.length||verified.some(r=>!r||!expected.has(r.id)||!['MODEL_VERIFIED','REVIEW_REQUIRED'].includes(r.status)))throw Error('INCOMPLETE_MODEL_RESULTS');
 const received=new Set(verified.map(r=>r.id));
 const missing=plan.pending.filter(r=>!received.has(r.id)).map(r=>({id:r.id,status:'MODEL_INCOMPLETE'}));
 const all=[...plan.reused,...verified,...missing,...plan.deferred];
 if(all.length!==plan.rows.length||new Set(all.map(r=>r.id)).size!==all.length)throw Error('ROUTING_INCOMPLETE');
 const byId=new Map(plan.rows.map(r=>[r.id,r.record])),modelTerms=new Map(plan.pending.map(r=>[r.id,r.terms])),approved=[],unresolved=[],failures=[];
 for(const result of all){
  const r=byId.get(result.id);
  if(!r)throw Error('UNKNOWN_RESULT');
  if(['APPROVED_MEMORY','MODEL_VERIFIED'].includes(result.status)){
   if(typeof result.ko!=='string'||!result.ko.trim())throw Error('INVALID_CANDIDATE');
   const issue=translationIssue(r.en??r.key,result.ko,modelTerms.get(result.id));
   if(issue){
    unresolved.push({id:r.id,sourceHash:r.sourceHash,reason:issue});
    if(result.status==='MODEL_VERIFIED')failures.push({...r,reason:issue});
    continue;
   }
   approved.push({...r,ko:result.ko,approved:true,origin:result.status});
  }else{
   unresolved.push({id:r.id,sourceHash:r.sourceHash,reason:result.status});
   if(result.status==='REVIEW_REQUIRED')failures.push({...r,reason:result.status});
  }
 }
 return {build:plan.build,rows:approved,unresolved,failures};
}
export async function reconcile(work,game,wiki,entries,{publishedEntries,retired={},decisions={}}={}){
 if(!game.build||game.build!==wiki.build)throw Error('CURRENT_SOURCE_BUILD_MISMATCH');
 const sources=new Map();
 for(const row of [...game.rows,...wiki.rows]){
  const current=await identify(row);
  const previous=sources.get(current.id);
  if(previous&&previous.sourceHash!==current.sourceHash)throw Error('CURRENT_SOURCE_CONFLICT');
  sources.set(current.id,current);
 }
 const memory=buildMemory(entries,decisions),rows=[],skipped=[],failures=[],publishedIndex=approvedSourceIndex(publishedEntries??{}),publishedWiki=wikiTranslationLookup({entries:publishedEntries??{}});
 function conflict(row){
  const source=sources.get(row.id),existing=entries[row.id];
  let reason=null;
  if(!source)reason='SOURCE_NOT_OBSERVED';
  else if(source.sourceHash!==row.sourceHash)reason='SOURCE_CHANGED';
  else if(retired[row.id]===row.sourceHash)reason='RETIRED_SOURCE';
  else if((row.kind==='wiki'?publishedWiki[row.sourceHash]!==undefined:resolvedRecord(row,publishedEntries??{},publishedIndex)?.sourceHash===row.sourceHash))reason='ALREADY_PUBLISHED';
  else if(row.baseline===undefined&&existing)reason='EXISTING_TRANSLATION';
  else if(row.baseline===null&&existing)reason='TRANSLATION_ADDED';
  else if(row.baseline!==null&&row.baseline!==undefined&&!existing)reason='TRANSLATION_DELETED';
  else if(row.baseline&&recordHash(existing)!==row.baseline.recordHash)reason='TRANSLATION_CHANGED';
  return reason;
 }
 for(const row of work.rows){
  const reason=conflict(row);
  if(reason)skipped.push({id:row.id,sourceHash:row.sourceHash,reason});
  else{
   const issue=translationIssue(row.en??row.key,row.ko,memory.terms(row.en??row.key));
   if(issue){
    skipped.push({id:row.id,sourceHash:row.sourceHash,reason:issue});
    if(row.origin==='MODEL_VERIFIED')failures.push({...row,reason:issue});
   }else rows.push(row);
  }
 }
 for(const row of work.failures??[])if(!conflict(row))failures.push(row);
 return {build:game.build,rows,unresolved:[...work.unresolved,...skipped],skipped,failures};
}
export async function apply(work){
 const catalog=await loadCatalog(),{base,extra}=catalog;
 const prev=await read('translations/catalog.json');
 const memory=buildMemory(mergeRecords(base,extra).entries,catalog.decisions);
 const approved=[];
 for(const row of work.rows){
  const r=await identify(row);
  if(r.id!==row.id||r.sourceHash!==row.sourceHash||row.approved!==true||translationIssue(r.en??r.key,r.ko,memory.terms(r.en??r.key)))throw Error('INVALID_APPROVED_ROW');
  const existing=base.entries[r.id]??extra.entries[r.id];
  if(existing?.sourceHash===r.sourceHash)continue;
  const record={...existing,sourceHash:r.sourceHash,ko:r.ko,placeholders:placeholders(r.en??r.key)};
  if(r.kind==='wiki')record.scope='wiki';
  const target=Object.hasOwn(base.entries,r.id)?base:extra;
  target.entries[r.id]=record;
  if(Object.hasOwn(base.entries,r.id)&&Object.hasOwn(extra.entries,r.id))extra.entries[r.id]=record;
  approved.push(r);
 }
 if(!approved.length)return 0;
 const version=/^(\d+)\.(\d+)\.(\d+)$/.exec(extra.version);
 if(!version)throw Error('INVALID_VERSION');
 extra.version=version[1]+'.'+version[2]+'.'+(Number(version[3])+1);
 extra.gameBuild=work.build;
 await saveParts(base,extra,approved);
 const next=await read('translations/catalog.json');
 await writeFile('translations/catalog.json',JSON.stringify({...prev,...next},null,2)+'\n');
 await loadCatalog();
 return approved.length;
}
async function main(){
 const [mode,dir,llmdir,publishedDir,retainedPath]=process.argv.slice(2);
 if(mode==='plan'){
  const catalog=await loadCatalog(),pack=mergeRecords(catalog.base,catalog.extra),entries=pack.entries;
  const previous=publishedDir?{raw:await readFile(join(publishedDir,'ko.json'),'utf8'),manifest:await read(join(publishedDir,'manifest.json'))}:null;
  const published=previous?await validatePublication(previous):undefined;
  const publishedEntries=published?.entries;
  const {retired={},reviewHolds={},publicationVersionFloor='0.4.0'}=await read('translations/catalog.json');
  const publicationRequired=previous?(await preparePublication(pack,previous,retired,publicationVersionFloor)).changed:true;
  const retained=retainedPath?await read(retainedPath):[];
  const p=await plan(await read(join(dir,'game.json')),await read(join(dir,'wiki.json')),entries,catalog.decisions,{limit:Number(process.env.RO_TRANSLATION_LIMIT??'200'),publishedEntries,retired,reviewHolds,retained,publicationRequired,attempt:process.env.GITHUB_RUN_ID??null});
  p.publishedBuild=published?.gameBuild??null;
  await mkdir(llmdir,{recursive:true,mode:0o700});
  await write(join(dir,'plan.json'),p);
  await write(join(llmdir,'pending.json'),p.pending);
  const counts={};
  for(const item of p.diagnostics){counts[item.reason]=(counts[item.reason]??0)+1;console.log('TRANSLATION_DIAGNOSTIC '+JSON.stringify(item));}
  console.log('TRANSLATION_DIAGNOSTIC_COUNTS '+JSON.stringify(counts));
  const byId=new Map(p.rows.map(r=>[r.id,r.record]));
  for(const item of p.deferred){const {id,sourceHash}=byId.get(item.id);console.log('TRANSLATION_ROUTING '+JSON.stringify({id,sourceHash,reason:item.status}));}
  console.log('LLM_PLAN '+JSON.stringify({build:p.build,missing:p.rows.length,reused:p.reused.length,pending:p.pending.length,deferred:p.deferred.length,publicationPending:p.deployment.pending.length,publicationConflicts:p.deployment.conflicts.length}));
 }else if(mode==='apply'||mode==='apply-current'){
  const p=await read(join(dir,'plan.json'));
  const verified=p.pending.length?await read(join(llmdir,'verified.json')):[];
  let work=await assemble(p,verified),reviewUpdate=null;
  if(mode==='apply-current'){
   const catalog=await loadCatalog(),entries=mergeRecords(catalog.base,catalog.extra).entries;
   const publishedEntries=publishedDir?(await validatePublication({raw:await readFile(join(publishedDir,'ko.json'),'utf8'),manifest:await read(join(publishedDir,'manifest.json'))})).entries:undefined;
   const {retired={},reviewHolds={}}=await read('translations/catalog.json');
   work=await reconcile(work,await read(join(dir,'current-game.json')),await read(join(dir,'current-wiki.json')),entries,{publishedEntries,retired,decisions:catalog.decisions});
   reviewUpdate=advanceReviewState(reviewHolds,p,work);
  }
  const count=await apply(work);
  if(reviewUpdate){
   const catalog=await read('translations/catalog.json');
   if(JSON.stringify(catalog.reviewHolds??{})!==JSON.stringify(reviewUpdate.state)){
    await writeFile('translations/catalog.json',JSON.stringify({...catalog,reviewHolds:reviewUpdate.state},null,2)+'\n');
   }
  }
  await write(join(dir,'summary.json'),{build:work.build,candidates:count,memory:p.reused.length,model:work.rows.filter(r=>r.origin==='MODEL_VERIFIED').length,skipped:work.skipped??[],unresolved:work.unresolved,reviewState:reviewUpdate?.state,manualReview:reviewUpdate?.manualReview??0});
  for(const {id,sourceHash,reason} of work.unresolved)console.log('LLM_UNRESOLVED '+JSON.stringify({id,sourceHash,reason}));
  console.log('LLM_UPDATE_CANDIDATES='+count+' UNRESOLVED='+work.unresolved.length);
 }else throw Error('UPDATE_MODE');
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href)await main();
