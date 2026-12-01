import {readFile} from 'node:fs/promises';
import {isDeepStrictEqual} from 'node:util';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {identify,validateRecords} from '../src/core.mjs';
import {translationIssue} from './translation-quality.mjs';

// Compare against the actual released pack, not the previous main commit.
// A version bump or classification-only edit does not require a source scan.
export function changedRecords(previous,next){
 return Object.entries(next.entries).filter(([id,r])=>!isDeepStrictEqual(previous.entries[id],r)).map(([id,record])=>({id,record}));
}
export async function verifyCurrentRecords(changes,game,wiki){
 if(!game.build||game.build!==wiki.build)throw Error('SOURCE_BUILD_MISMATCH');
 const sources=new Map(),wikiSources=new Map();
 for(const raw of [...game.rows,...wiki.rows]){
  const row=await identify(raw);
  if(raw.id!==row.id||raw.sourceHash!==row.sourceHash)throw Error('SOURCE_ID_MISMATCH');
  const old=sources.get(row.id);
  if(old&&old.sourceHash!==row.sourceHash)throw Error('SOURCE_CONFLICT');
  sources.set(row.id,row);
  if(row.kind==='wiki')wikiSources.set(row.sourceHash,row);
 }
 for(const {id,record} of changes){
  // The runtime wiki identity is the exact source hash. Never fall back to
  // another game record or to a different hash for an observed ID.
  const source=sources.get(id)??(record.scope==='wiki'?wikiSources.get(record.sourceHash):undefined);
  if(!source)throw Error('SOURCE_NOT_OBSERVED '+id);
  if(source.sourceHash!==record.sourceHash)throw Error('SOURCE_CHANGED '+id);
  if((source.kind==='wiki')!==(record.scope==='wiki'))throw Error('SOURCE_SCOPE_MISMATCH '+id);
  const issue=translationIssue(source.en??source.key,record.ko);
  if(issue)throw Error(issue+' '+id);
 }
 return {build:game.build,checked:changes.length};
}
async function main(){
 const [mode,previousPath,gamePath,wikiPath]=process.argv.slice(2);
 const read=async path=>JSON.parse(await readFile(path,'utf8'));
 const previous=validateRecords(await read(previousPath)),next=validateRecords(await read('dist/published/ko.json'));
 const changes=changedRecords(previous,next);
 if(mode==='changed')console.log(changes.length);
 else if(mode==='verify'){
  const result=await verifyCurrentRecords(changes,await read(gamePath),await read(wikiPath));
  console.log('MANUAL_PUBLICATION_VERIFIED '+JSON.stringify(result));
 }else throw Error('INVALID_MANUAL_PUBLICATION_MODE');
}
if(process.argv[1]&&import.meta.url===pathToFileURL(resolve(process.argv[1])).href)await main();
