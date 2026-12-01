import {readFile} from 'node:fs/promises';
import {identify,placeholders} from '../src/core.mjs';
const file=process.argv[2],version=process.argv[3];if(!file||!version)throw Error('Usage: node tools/import.mjs private/worklist.json NEW_VERSION');
import {loadCatalog,mergeRecords,saveParts} from './records.mjs';
import {translationIssue} from './translation-quality.mjs';
import {buildMemory} from './llm/memory.mjs';
const work=JSON.parse(await readFile(file,'utf8'));
const {base,extra,decisions}=await loadCatalog();
const memory=buildMemory(mergeRecords(base,extra).entries,decisions);
if(extra.version===version)throw Error('Bump translation version');
const approvedRows=[];
for(const row of work.rows){
  if(row.approved!==true)continue;
  const r=await identify(row);
  if(r.id!==row.id||r.sourceHash!==row.sourceHash)throw Error('Invalid approved row: '+r.id);
  const issue=translationIssue(r.en??r.key,r.ko,memory.terms(r.en??r.key));
  if(issue)throw Error('Invalid approved row: '+r.id+' '+issue);
  const target=Object.hasOwn(base.entries,r.id)?base:extra;
  const record={...target.entries[r.id],sourceHash:r.sourceHash,ko:r.ko,placeholders:placeholders(r.en??r.key)};
  if(r.kind==='wiki')record.scope='wiki';
  target.entries[r.id]=record;
  // One logical ID may have two original positions. Keep both views identical.
  if(Object.hasOwn(base.entries,r.id)&&Object.hasOwn(extra.entries,r.id))extra.entries[r.id]=record;
  approvedRows.push(r);
}
if(!approvedRows.length)throw Error('No approved translations');
extra.version=version;extra.gameBuild=work.build;
await saveParts(base,extra,approvedRows);console.log('Imported '+approvedRows.length+' approved translations');
