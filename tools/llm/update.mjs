import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {join,resolve} from 'node:path';
import {pathToFileURL} from 'node:url';
import {identify,placeholders,approvedSourceIndex,resolvedRecord,wikiTranslationLookup} from '../../src/core.mjs';
import {loadCatalog,mergeRecords,saveParts} from '../records.mjs';
import {buildMemory} from './memory.mjs';
import {translationIssue} from '../translation-quality.mjs';
import {validatePublication} from '../publish-data.mjs';
const read=async p=>JSON.parse(await readFile(p,'utf8'));
const write=async(p,v)=>writeFile(p,JSON.stringify(v,null,2)+'\n',{mode:0o600});
const recordHash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
export async function plan(game,wiki,entries,decisions={},{limit=200,publishedEntries,retired={}}={}){
 if(!Number.isSafeInteger(limit)||limit<1)throw Error('INVALID_TRANSLATION_LIMIT');
 if(!game.build||game.build!==wiki.build)throw Error('SOURCE_BUILD_MISMATCH');
 const memory=buildMemory(entries,decisions),seen=new Map(),rows=[],pending=[],reused=[],deferred=[];
 const deployment={pending:[],conflicts:[]};
 const managedIndex=approvedSourceIndex(entries),releasedIndex=approvedSourceIndex(publishedEntries??{});
 const managedWiki=wikiTranslationLookup({entries}),releasedWiki=wikiTranslationLookup({entries:publishedEntries??{}});
 function current(row,records,index,wiki){
  if(row.kind==='wiki')return wiki[row.sourceHash]??null;
  const record=resolvedRecord(row,records,index);
  return record?.sourceHash===row.sourceHash?record.ko:null;
 }
 const managed=row=>current(row,entries,managedIndex,managedWiki);
 const released=row=>current(row,publishedEntries??{},releasedIndex,releasedWiki);
 if(publishedEntries!==undefined){
  const observed=new Map();
  for(const row of [...(game.observed??game.rows),...(wiki.observed??wiki.rows)]){
   if(!/^[a-f0-9]{64}$/.test(row.id)||!/^[a-f0-9]{64}$/.test(row.sourceHash))throw Error('INVALID_OBSERVED_SOURCE');
   if(observed.has(row.id)&&observed.get(row.id).sourceHash!==row.sourceHash)throw Error('SOURCE_CONFLICT');
   observed.set(row.id,row);
  }
  for(const {id,sourceHash,kind} of observed.values()){
   const row={id,sourceHash,kind},m=managed(row),p=released(row);
   if(m!==null&&m!==p)deployment.pending.push(row);
   else if(m===null&&p!==null&&retired[id]!==sourceHash)deployment.conflicts.push(row);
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
  rows.push({id,record:{kind:r.kind,key:r.key,en:r.en,sourceHash:r.sourceHash,id:r.id,baseline:existing?{recordHash:recordHash(existing)}:null}});
  const exact=memory.lookupReusable(source,r.kind);
  if(retired[r.id]===r.sourceHash){
   deferred.push({id,status:'RETIRED_SOURCE'});
  }else if(publishedEntries!==undefined&&released(r)!==null){
   deferred.push({id,status:'DEPLOYED_SOURCE_CONFLICT'});
  }else if(exact!==null&&!translationIssue(source,exact,memory.terms(source))){
   reused.push({id,ko:exact,status:'APPROVED_MEMORY'});
  }else if(source==='1M'){
   deferred.push({id,status:'NUMERIC_SHORTHAND'});
  }else if(source.length>1200||/[\r\n]/.test(source)||pending.length>=limit){
   deferred.push({id,status:'REVIEW_REQUIRED'});
  }else{
   const context=r.kind==='wiki'?'wiki visible text':r.kind==='news'?'game patch notes':r.kind==='name'?'game item, monster or skill name':'game/talent language table';
   pending.push({id,source,context,terms:memory.terms(source)});
  }
 }
 return {build:game.build,rows,pending,reused,deferred,deployment};
}
export async function assemble(plan,verified){
 const expected=new Set(plan.pending.map(r=>r.id));
 if(!Array.isArray(verified)||new Set(verified.map(r=>r?.id)).size!==verified.length||verified.some(r=>!r||!expected.has(r.id)||!['MODEL_VERIFIED','REVIEW_REQUIRED'].includes(r.status)))throw Error('INCOMPLETE_MODEL_RESULTS');
 const received=new Set(verified.map(r=>r.id));
 const missing=plan.pending.filter(r=>!received.has(r.id)).map(r=>({id:r.id,status:'MODEL_INCOMPLETE'}));
 const all=[...plan.reused,...verified,...missing,...plan.deferred];
 if(all.length!==plan.rows.length||new Set(all.map(r=>r.id)).size!==all.length)throw Error('ROUTING_INCOMPLETE');
 const byId=new Map(plan.rows.map(r=>[r.id,r.record])),modelTerms=new Map(plan.pending.map(r=>[r.id,r.terms])),approved=[],unresolved=[];
 for(const result of all){
  const r=byId.get(result.id);
  if(!r)throw Error('UNKNOWN_RESULT');
  if(['APPROVED_MEMORY','MODEL_VERIFIED'].includes(result.status)){
   if(typeof result.ko!=='string'||!result.ko.trim())throw Error('INVALID_CANDIDATE');
   const issue=translationIssue(r.en??r.key,result.ko,modelTerms.get(result.id));
   if(issue){
    unresolved.push({id:r.id,sourceHash:r.sourceHash,reason:issue});
    continue;
   }
   approved.push({...r,ko:result.ko,approved:true,origin:result.status});
  }else unresolved.push({id:r.id,sourceHash:r.sourceHash,reason:result.status});
 }
 return {build:plan.build,rows:approved,unresolved};
}
export async function reconcile(work,game,wiki,entries,{publishedEntries,retired={}}={}){
 if(!game.build||game.build!==wiki.build)throw Error('CURRENT_SOURCE_BUILD_MISMATCH');
 const sources=new Map();
 for(const row of [...game.rows,...wiki.rows]){
  const current=await identify(row);
  const previous=sources.get(current.id);
  if(previous&&previous.sourceHash!==current.sourceHash)throw Error('CURRENT_SOURCE_CONFLICT');
  sources.set(current.id,current);
 }
 const rows=[],skipped=[],publishedIndex=approvedSourceIndex(publishedEntries??{}),publishedWiki=wikiTranslationLookup({entries:publishedEntries??{}});
 for(const row of work.rows){
  const source=sources.get(row.id),existing=entries[row.id];
  let reason=null;
  if(!source)reason='SOURCE_REMOVED';
  else if(source.sourceHash!==row.sourceHash)reason='SOURCE_CHANGED';
  else if(retired[row.id]===row.sourceHash)reason='RETIRED_SOURCE';
  else if((row.kind==='wiki'?publishedWiki[row.sourceHash]!==undefined:resolvedRecord(row,publishedEntries??{},publishedIndex)?.sourceHash===row.sourceHash))reason='ALREADY_PUBLISHED';
  else if(row.baseline===undefined&&existing)reason='EXISTING_TRANSLATION';
  else if(row.baseline===null&&existing)reason='TRANSLATION_ADDED';
  else if(row.baseline!==null&&row.baseline!==undefined&&!existing)reason='TRANSLATION_DELETED';
  else if(row.baseline&&recordHash(existing)!==row.baseline.recordHash)reason='TRANSLATION_CHANGED';
  if(reason)skipped.push({id:row.id,sourceHash:row.sourceHash,reason});
  else rows.push(row);
 }
 return {build:game.build,rows,unresolved:[...work.unresolved,...skipped],skipped};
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
 const [mode,dir,llmdir,publishedDir]=process.argv.slice(2);
 if(mode==='plan'){
  const catalog=await loadCatalog(),entries=mergeRecords(catalog.base,catalog.extra).entries;
  const published=publishedDir?await validatePublication({raw:await readFile(join(publishedDir,'ko.json'),'utf8'),manifest:await read(join(publishedDir,'manifest.json'))}):undefined;
  const publishedEntries=published?.entries;
  const {retired={}}=await read('translations/catalog.json');
  const p=await plan(await read(join(dir,'game.json')),await read(join(dir,'wiki.json')),entries,catalog.decisions,{limit:Number(process.env.RO_TRANSLATION_LIMIT??'200'),publishedEntries,retired});
  p.publishedBuild=published?.gameBuild??null;
  await mkdir(llmdir,{recursive:true,mode:0o700});
  await write(join(dir,'plan.json'),p);
  await write(join(llmdir,'pending.json'),p.pending);
  console.log('LLM_PLAN '+JSON.stringify({build:p.build,missing:p.rows.length,reused:p.reused.length,pending:p.pending.length,deferred:p.deferred.length,publicationPending:p.deployment.pending.length,publicationConflicts:p.deployment.conflicts.length}));
 }else if(mode==='apply'||mode==='apply-current'){
  const p=await read(join(dir,'plan.json'));
  const verified=p.pending.length?await read(join(llmdir,'verified.json')):[];
  let work=await assemble(p,verified);
  if(mode==='apply-current'){
   const catalog=await loadCatalog(),entries=mergeRecords(catalog.base,catalog.extra).entries;
   const publishedEntries=publishedDir?(await validatePublication({raw:await readFile(join(publishedDir,'ko.json'),'utf8'),manifest:await read(join(publishedDir,'manifest.json'))})).entries:undefined;
   const {retired={}}=await read('translations/catalog.json');
   work=await reconcile(work,await read(join(dir,'current-game.json')),await read(join(dir,'current-wiki.json')),entries,{publishedEntries,retired});
  }
  const count=await apply(work);
  await write(join(dir,'summary.json'),{build:work.build,candidates:count,memory:p.reused.length,model:work.rows.filter(r=>r.origin==='MODEL_VERIFIED').length,skipped:work.skipped??[],unresolved:work.unresolved});
  console.log('LLM_UPDATE_CANDIDATES='+count+' UNRESOLVED='+work.unresolved.length);
 }else throw Error('UPDATE_MODE');
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href)await main();
