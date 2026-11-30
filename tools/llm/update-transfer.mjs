// Seal only the immutable production plan and verified results across jobs.
import {readFile,writeFile,mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {seal,unseal} from './live-audit.mjs';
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
 if(p.kaggleHints)await write(join(llm,'kaggle-hints.json'),p.kaggleHints);
}else if(mode==='unpack-result'){
 const rows=await unpack('update-result');
 if(!Array.isArray(rows))throw Error('INVALID_TRANSFER_RESULTS');
 await mkdir(dest,{recursive:true,mode:0o700});await write(join(dest,'verified.json'),rows);
}else throw Error('INVALID_TRANSFER_MODE');
