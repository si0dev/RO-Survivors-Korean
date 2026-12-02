// Seal only the immutable production plan and verified results across jobs.
import {readFile,writeFile,mkdir,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {seal,unseal} from './live-audit.mjs';
import {assemble} from './update.mjs';
import {identify} from '../../src/core.mjs';
import {execFileSync} from 'node:child_process';
import {wikiRuntimeKey} from '../wiki-verification-key.mjs';
const [mode,src,dest,llm]=process.argv.slice(2);
const read=async(path)=>JSON.parse(await readFile(path,'utf8'));
const write=async(path,obj)=>writeFile(path,JSON.stringify(obj)+'\n',{mode:0o600});
async function pack(file,name){
 await mkdir(dest,{recursive:true,mode:0o700});
 await writeFile(join(dest,name+'.enc'),seal(await read(join(src,file)),name),{mode:0o600});
}
async function unpack(name){
 return unseal(await readFile(join(src,name+'.enc')),name);
}
if(mode==='pack-plan')await pack('plan.json','update-plan');
else if(mode==='pack-result')await pack('verified.json','update-result');
else if(mode==='unpack-plan'){
 const p=await unpack('update-plan');
 if(!Array.isArray(p.pending)||!Array.isArray(p.rows)||!p.build)throw Error('INVALID_TRANSFER_PLAN');
 await mkdir(dest,{recursive:true,mode:0o700});await mkdir(llm,{recursive:true,mode:0o700});
 await write(join(dest,'plan.json'),p);await write(join(llm,'pending.json'),p.pending);
}else if(mode==='unpack-result'){
 const rows=await unpack('update-result');
 if(!Array.isArray(rows))throw Error('INVALID_TRANSFER_RESULTS');
 await mkdir(dest,{recursive:true,mode:0o700});await write(join(dest,'verified.json'),rows);
}else if(mode==='prepare-resume'){
 const p=await read(join(dest,'plan.json'));
 const previous=await unpack('update-result');
 await assemble(p,previous);
 const received=new Set(previous.map(r=>r.id));
 const pending=p.pending.filter(r=>!received.has(r.id));
 await write(join(llm,'previous-verified.json'),previous);
 await write(join(llm,'pending.json'),pending);
 // Never mistake the preceding provider's file for a fresh result.
 await rm(join(llm,'verified.json'),{force:true});
 console.log(pending.length);
}else if(mode==='merge-resume'){
 const p=await read(join(src,'plan.json'));
 const previous=await read(join(dest,'previous-verified.json'));
 const next=await read(join(dest,'verified.json'));
 const merged=[...previous,...next];
 await assemble(p,merged);
 await write(join(dest,'verified.json'),merged);
}else if(mode==='remaining'){
 const p=await read(join(src,'plan.json'));
 const verified=await read(join(dest,'verified.json'));
 await assemble(p,verified);
 console.log(p.pending.length-verified.length);
}else if(mode==='collect-retained'){
 const p=await read(join(src,'plan.json'));
 const verified=await read(join(dest,'verified.json'));
 const work=await assemble(p,verified),retained=await read(llm);
 if(!Array.isArray(retained))throw Error('INVALID_RETAINED_RESULTS');
 for(const row of work.rows){
  const r=await identify(row);
  if(r.id!==row.id||r.sourceHash!==row.sourceHash)throw Error('INVALID_RETAINED_IDENTITY');
  if(row.baseline!==undefined)retained.push({id:row.id,sourceHash:row.sourceHash,baseline:row.baseline,ko:row.ko});
 }
 for(const row of work.failures??[]){
  const r=await identify(row);
  if(r.id!==row.id||r.sourceHash!==row.sourceHash)throw Error('INVALID_RETAINED_IDENTITY');
  if(row.baseline!==undefined)retained.push({id:row.id,sourceHash:row.sourceHash,baseline:row.baseline,status:'REVIEW_REQUIRED'});
 }
 await write(llm,retained);
}else if(mode==='refresh-management'){
 if(!/^[a-f0-9]{40}$/.test(src)||execFileSync('git',['rev-parse','HEAD'],{encoding:'utf8'}).trim()!==src)throw Error('INVALID_INVENTORY_SHA');
 execFileSync('git',['fetch','--no-tags','origin','refs/heads/main'],{stdio:['ignore','ignore','inherit']});
 const latest=execFileSync('git',['rev-parse','FETCH_HEAD'],{encoding:'utf8'}).trim();
 // Keep the worker's immutable execution code; only read the latest management
 // records. If runtime/policy changed, a fresh run must use the new code.
 try{
  execFileSync('git',['diff','--quiet',src,latest,'--','src/','tools/','package.json','package-lock.json','.github/workflows/auto-translate.yml','.github/workflows/kaggle-translation-worker.yml','.github/workflows/colab-translation-worker.yml']);
 }catch{throw Error('INVENTORY_EXECUTION_CODE_CHANGED');}
 execFileSync('git',['restore','--source='+latest,'--worktree','--','translations/']);
 console.log('INVENTORY_MANAGEMENT_SHA='+latest);
}else if(mode==='compatible'){
 if(!/^[a-f0-9]{40}$/.test(src)||!/^[a-f0-9]{40}$/.test(dest))throw Error('INVALID_RECOVERY_SHA');
 // A verified result is reusable only while its meaning, routing and
 // structural validation contracts remain compatible. Management-only edits,
 // notification changes and unrelated CI/maintenance do not invalidate it.
 execFileSync('git',['diff','--quiet',src,dest,'--',
  'src/core.mjs','src/language-adapter.mjs','tools/llm/live-audit.mjs',
  'tools/translation-quality.mjs','tools/llm/approved-terms.json',
  'tools/llm/colab-translate.py','tools/llm/colab-review.py','tools/llm/pipeline.py',
  'tools/llm/colab-profiles.json','tools/llm/memory.mjs','tools/llm/update.mjs',
  'tools/llm/kaggle-translate-remote.py','tools/llm/kaggle-model.py','tools/llm/colab-model.py']);
 const key=sha=>wikiRuntimeKey(...['src/browser.mjs','src/session.mjs','package.json'].map(path=>execFileSync('git',['show',sha+':'+path],{encoding:'utf8'})));
 if(key(src)!==key(dest))throw Error('TRANSLATION_RUNTIME_CHANGED');
}else throw Error('INVALID_TRANSFER_MODE');
