// Seal only the immutable production plan and verified results across jobs.
import {readFile,writeFile,mkdir,rm} from 'node:fs/promises';
import {join} from 'node:path';
import {seal,unseal} from './live-audit.mjs';
import {assemble} from './update.mjs';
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
}else throw Error('INVALID_TRANSFER_MODE');
