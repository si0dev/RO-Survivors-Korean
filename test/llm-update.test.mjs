import {test} from 'node:test';
import assert from 'node:assert/strict';
import {identify} from '../src/core.mjs';
import {plan,assemble,reconcile,advanceReviewState} from '../tools/llm/update.mjs';
test('production plan uses only new or changed source and unique memory',async()=>{
 const a=await identify({kind:'ui',key:'a',en:'Settings'}),b=await identify({kind:'wiki',key:'Settings',en:'Settings'}),c=await identify({kind:'ui',key:'c',en:'New skill'});
 const p=await plan({build:'one',rows:[a,c]},{build:'one',rows:[b]},{[a.id]:{sourceHash:a.sourceHash,ko:'설정',placeholders:[]}},{[a.id]:{type:'fixed',reason:'stable-label'}});
 assert.equal(p.rows.length,2);
 assert.equal(p.pending.length,1);
 assert.equal(p.reused.length,1);
 const work=await assemble(p,[{id:p.pending[0].id,ko:'신규 스킬',status:'MODEL_VERIFIED'}]);
 assert.equal(work.rows.length,2);
 assert.equal(work.unresolved.length,0);
 const incomplete=await assemble(p,[]);
 assert.equal(incomplete.rows.length,1);
 assert.equal(incomplete.unresolved[0].reason,'MODEL_INCOMPLETE');
 const rejected=await assemble(p,[{id:p.pending[0].id,ko:'',status:'REVIEW_REQUIRED'}]);
 assert.equal(rejected.rows.length,1);
 assert.equal(rejected.unresolved.length,1);
 await assert.rejects(plan({build:'one',rows:[]},{build:'two',rows:[]},{}),/SOURCE_BUILD_MISMATCH/);
});
test('changed source never reuses old translation or ambiguous hash',async()=>{
 const a=await identify({kind:'ui',key:'a',en:'New name'}),old=await identify({kind:'ui',key:'a',en:'Old name'});
 const p=await plan({build:'one',rows:[a]},{build:'one',rows:[]},{[a.id]:{sourceHash:old.sourceHash,ko:'이전 이름',placeholders:[]},b:{sourceHash:a.sourceHash,ko:'이름 A',placeholders:[]},c:{sourceHash:a.sourceHash,ko:'이름 B',placeholders:[]}});
 assert.equal(p.pending.length,1);
 assert.equal(p.reused.length,0);
});

test('recovery authenticates the original run and reseals for the new run',async()=>{
 const {mkdtemp,mkdir,writeFile,readFile,rm}=await import('node:fs/promises');
 const {tmpdir}=await import('node:os');
 const {join}=await import('node:path');
 const {spawnSync}=await import('node:child_process');
 const dir=await mkdtemp(join(tmpdir(),'ro-transfer-test-'));
 const planDir=join(dir,'plan'),sealed=join(dir,'sealed'),results=join(dir,'results'),restored=join(dir,'restored'),llm=join(dir,'llm');
 const plan={build:'test',rows:[],pending:[]},verified=[{id:'1',status:'MODEL_VERIFIED',ko:'검수'}];
 const run=(id,...args)=>spawnSync(process.execPath,['tools/llm/update-transfer.mjs',...args],{env:{...process.env,AUDIT_SEAL_SECRET:'test-secret',GITHUB_REPOSITORY:'test/repo',GITHUB_RUN_ID:id},encoding:'utf8'});
 const ok=(id,...args)=>{const r=run(id,...args);assert.equal(r.status,0,r.stderr);};
 try{
  await mkdir(planDir);await mkdir(results);
  await writeFile(join(planDir,'plan.json'),JSON.stringify(plan));
  await writeFile(join(results,'verified.json'),JSON.stringify(verified));
  ok('101','pack-plan',planDir,sealed);ok('101','pack-result',results,sealed);
  assert.notEqual(run('202','unpack-plan',sealed,restored,llm).status,0);
  assert.notEqual(run('202','unpack-result',sealed,llm).status,0);
  ok('101','unpack-plan',sealed,restored,llm);ok('101','unpack-result',sealed,llm);
  ok('202','pack-plan',restored,sealed);ok('202','pack-result',llm,sealed);
  ok('202','unpack-plan',sealed,restored,llm);ok('202','unpack-result',sealed,llm);
  assert.deepEqual(JSON.parse(await readFile(join(restored,'plan.json'),'utf8')),plan);
  assert.deepEqual(JSON.parse(await readFile(join(llm,'verified.json'),'utf8')),verified);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('production plan honors a configured per-run model translation limit',async()=>{
 const rows=await Promise.all(['First skill','Second skill','Third skill'].map((en,i)=>identify({kind:'ui',key:'limit-'+i,en})));
 const p=await plan({build:'one',rows},{build:'one',rows:[]},{},{},{limit:2});
 assert.equal(p.pending.length,2);
 assert.equal(p.deferred.length,1);
 assert.equal(p.deferred[0].status,'BATCH_LIMIT');
});

test('default batch size remains 200 and a larger configured batch is honored',async()=>{
 const rows=await Promise.all(Array.from({length:201},(_,i)=>identify({kind:'ui',key:'batch-'+i,en:'Skill '+i})));
 const game={build:'one',rows},wiki={build:'one',rows:[]};
 const standard=await plan(game,wiki,{});
 assert.equal(standard.pending.length,200);
 assert.equal(standard.deferred.length,1);
 const larger=await plan(game,wiki,{},{},{limit:201});
 assert.equal(larger.pending.length,201);
 assert.equal(larger.deferred.length,0);
 for(const limit of [0,-1,1.5,NaN,Infinity])await assert.rejects(plan(game,wiki,{},{},{limit}),/INVALID_TRANSLATION_LIMIT/);
});

test('an identical source hash does not authorize reuse in an uncertain context',async()=>{
 const a=await identify({kind:'ui',key:'charge-battery',en:'Charge'}),b=await identify({kind:'name',key:'charge-skill',en:'Charge'});
 const entries={[a.id]:{sourceHash:a.sourceHash,ko:'충전',placeholders:[]}};
 const p=await plan({build:'one',rows:[a,b]},{build:'one',rows:[]},entries,{[a.id]:{type:'variable',reason:'insufficient-context'}});
 assert.equal(p.reused.length,0);
 assert.equal(p.pending.length,1);
});

test('a partial verified batch retains independent successes but rejects corrupt result identity',async()=>{
 const rows=await Promise.all(['Damage +2','Damage +3','Damage +4'].map((en,i)=>identify({kind:'ui',key:'partial-'+i,en})));
 const p=await plan({build:'one',rows},{build:'one',rows:[]},{});
 const first={id:p.pending[0].id,ko:'피해 +2',status:'MODEL_VERIFIED'};
 const result=await assemble(p,[first]);
 assert.deepEqual(result.rows.map(r=>r.id),[rows[0].id]);
 assert.deepEqual(result.unresolved.map(r=>[r.id,r.reason]),[[rows[1].id,'MODEL_INCOMPLETE'],[rows[2].id,'MODEL_INCOMPLETE']]);
 await assert.rejects(assemble(p,[first,first]),/INCOMPLETE_MODEL_RESULTS/);
 await assert.rejects(assemble(p,[{...first,id:'unknown'}]),/INCOMPLETE_MODEL_RESULTS/);
});

test('release baseline detects unpublished management data and prevents retranslating deployed or retired records',async()=>{
 const [a,b,c,d]=await Promise.all(['Alpha','Beta','Gamma','Delta'].map((en,i)=>identify({kind:'ui',key:'release-'+i,en})));
 const record=(row,ko)=>({sourceHash:row.sourceHash,ko,placeholders:[]});
 const entries={[a.id]:record(a,'관리 번역')};
 const publishedEntries={[a.id]:record(a,'이전 번역'),[b.id]:record(b,'배포 번역')};
 const retired={[c.id]:c.sourceHash};
 const game={build:'one',rows:[b,c,d],observed:[a,b,c,d].map(({id,sourceHash,kind})=>({id,sourceHash,kind}))};
 const p=await plan(game,{build:'one',rows:[]},entries,{},{publishedEntries,retired});
 assert.deepEqual(p.deployment.pending.map(r=>r.id),[a.id]);
 assert.deepEqual(p.deployment.conflicts.map(r=>r.id),[b.id]);
 assert.deepEqual(p.pending.map(r=>r.source),['Delta']);
 const result=await assemble(p,[{id:p.pending[0].id,ko:'델타',status:'MODEL_VERIFIED'}]);
 assert.deepEqual(result.rows.map(r=>r.id),[d.id]);
 assert.deepEqual(result.unresolved.map(r=>r.reason).sort(),['DEPLOYED_SOURCE_CONFLICT','RETIRED_SOURCE']);
});

test('a subsequent plan does not repeat the 150 verified items from a 200-item partial run',async()=>{
 const rows=await Promise.all(Array.from({length:200},(_,i)=>identify({kind:'ui',key:'resume-'+i,en:'Damage +'+(i+1)})));
 const game={build:'one',rows},wiki={build:'one',rows:[]};
 const first=await plan(game,wiki,{});
 const work=await assemble(first,first.pending.slice(0,150).map((r,i)=>({id:r.id,ko:'피해 +'+(i+1),status:'MODEL_VERIFIED'})));
 const entries=Object.fromEntries(work.rows.map(r=>[r.id,{sourceHash:r.sourceHash,ko:r.ko,placeholders:[]}]));
 const next=await plan(game,wiki,entries);
 assert.equal(work.rows.length,150);
 assert.equal(next.pending.length,50);
 assert.deepEqual(next.rows.map(r=>r.record.id),rows.slice(150).map(r=>r.id));
});

test('provider handoff processes only missing IDs and preserves earlier verified results',async()=>{
 const {mkdtemp,mkdir,writeFile,readFile,rm}=await import('node:fs/promises');
 const {tmpdir}=await import('node:os');
 const {join}=await import('node:path');
 const {spawnSync}=await import('node:child_process');
 const dir=await mkdtemp(join(tmpdir(),'ro-provider-handoff-'));
 const input=join(dir,'input'),llm=join(dir,'llm'),sealed=join(dir,'sealed');
 const sources=await Promise.all([1,2,3].map(n=>identify({kind:'ui',key:'handoff-'+n,en:'Damage +'+n})));
 const p=await plan({build:'test',rows:sources},{build:'test',rows:[]},{});
 const first={id:p.pending[0].id,ko:'피해 +1',status:'MODEL_VERIFIED'};
 const rejected={id:p.pending[1].id,ko:'',status:'REVIEW_REQUIRED'};
 const last={id:p.pending[2].id,ko:'피해 +3',status:'MODEL_VERIFIED'};
 const run=(...args)=>spawnSync(process.execPath,['tools/llm/update-transfer.mjs',...args],{env:{...process.env,AUDIT_SEAL_SECRET:'test-secret',GITHUB_REPOSITORY:'test/repo',GITHUB_RUN_ID:'101'},encoding:'utf8'});
 const ok=(...args)=>{const r=run(...args);assert.equal(r.status,0,r.stderr);};
 try{
  await mkdir(input);await mkdir(llm);
  await writeFile(join(input,'plan.json'),JSON.stringify(p));
  await writeFile(join(llm,'verified.json'),JSON.stringify([first,rejected]));
  ok('pack-result',llm,sealed);
  const retained=join(dir,'retained.json');
  await writeFile(retained,'[]');
  ok('collect-retained',input,llm,retained);
  assert.deepEqual(JSON.parse(await readFile(retained,'utf8')),[{id:sources[0].id,sourceHash:sources[0].sourceHash,baseline:null,ko:'피해 +1'},{id:sources[1].id,sourceHash:sources[1].sourceHash,baseline:null,status:'REVIEW_REQUIRED'}]);
  ok('prepare-resume',sealed,input,llm);
  assert.deepEqual(JSON.parse(await readFile(join(llm,'pending.json'),'utf8')),[p.pending[2]]);
  await writeFile(join(llm,'verified.json'),JSON.stringify([first]));
  assert.notEqual(run('merge-resume',input,llm).status,0,'provider cannot replace earlier IDs');
  await writeFile(join(llm,'verified.json'),JSON.stringify([last]));
  ok('merge-resume',input,llm);
  const merged=JSON.parse(await readFile(join(llm,'verified.json'),'utf8'));
  assert.deepEqual(merged,[first,rejected,last]);
  const work=await assemble(p,merged);
  assert.deepEqual(work.rows.map(r=>r.id),[sources[0].id,sources[2].id]);
 }finally{await rm(dir,{recursive:true,force:true});}
});

test('quality rejection is bounded per source hash, while missing system results do not consume attempts',async()=>{
 const [a,b]=await Promise.all(['Damage +2','Damage +3'].map((en,i)=>identify({kind:'ui',key:'hold-'+i,en})));
 const game={build:'one',rows:[a,b]},wiki={build:'one',rows:[]};
 let state={};
 for(const attempt of ['101','102']){
  const p=await plan(game,wiki,{},{},{reviewHolds:state,attempt});
  const work=await reconcile(await assemble(p,[{id:p.pending[0].id,ko:'',status:'REVIEW_REQUIRED'}]),game,wiki,{});
  state=advanceReviewState(state,p,work).state;
  // Replaying a sealed result is not another independent attempt.
  state=advanceReviewState(state,p,work).state;
 }
 assert.deepEqual(state[a.id],{sourceHash:a.sourceHash,attempts:['101','102']});
 assert.equal(state[b.id],undefined);
 const next=await plan(game,wiki,{},{},{reviewHolds:state,attempt:'103'});
 assert.deepEqual(next.pending.map(r=>r.source),['Damage +3']);
 assert.equal(next.deferred[0].status,'MANUAL_REVIEW');
 const changed=await identify({kind:'ui',key:'hold-0',en:'Damage +4'});
 const fresh=await plan({build:'two',rows:[changed]},{build:'two',rows:[]},{},{},{reviewHolds:state,attempt:'104'});
 assert.equal(fresh.pending.length,1);
});

test('a stale or manually resolved failure cannot consume a current source retry',async()=>{
 const row=await identify({kind:'ui',key:'stale-failure',en:'Damage +2'});
 const game={build:'one',rows:[row]},wiki={build:'one',rows:[]};
 const p=await plan(game,wiki,{},{},{attempt:'101'});
 const rejected=await assemble(p,[{id:p.pending[0].id,ko:'',status:'REVIEW_REQUIRED'}]);
 const changed={build:'two',rows:[{kind:'ui',key:row.key,en:'Damage +3'}]};
 const stale=await reconcile(rejected,changed,{build:'two',rows:[]},{});
 assert.deepEqual(advanceReviewState({},p,stale).state,{});
 const manual=await reconcile(rejected,game,wiki,{[row.id]:{sourceHash:row.sourceHash,ko:'피해 +2',placeholders:[]}});
 assert.deepEqual(advanceReviewState({},p,manual).state,{});
});

test('inventory distinguishes mixed, changed, missing and unobserved records without deleting or retranslating existing mixed text',async()=>{
 const [mixed,changed,missing,unseen]=await Promise.all(['Ice skill','Damage +3','New item','Old item'].map((en,i)=>identify({kind:'ui',key:'diagnostic-'+i,en})));
 const old=await identify({kind:'ui',key:changed.key,en:'Damage +2'});
 const record=(r,ko)=>({sourceHash:r.sourceHash,ko,placeholders:[]});
 const entries={[mixed.id]:record(mixed,'Ice 스킬'),[changed.id]:record(old,'피해 +2'),[unseen.id]:record(unseen,'이전 아이템')};
 const game={build:'one',rows:[changed,missing],observed:[mixed,changed,missing].map(({id,sourceHash,kind})=>({id,sourceHash,kind}))};
 const p=await plan(game,{build:'one',rows:[],observed:[]},entries);
 assert.deepEqual(p.diagnostics.map(({id,reason})=>[id,reason]),[[mixed.id,'MIXED_TRANSLATION'],[changed.id,'SOURCE_CHANGED'],[missing.id,'MISSING_TRANSLATION'],[unseen.id,'SOURCE_NOT_OBSERVED']]);
 assert.deepEqual(p.pending.map(r=>r.source),['Damage +3','New item']);
 assert.equal(p.diagnostics.some(d=>Object.hasOwn(d,'source')),false);
});

test('structural manual holds are distinguished from a batch capacity limit',async()=>{
 const [a,b,c]=await Promise.all(['First','Second','A'.repeat(1201)].map((en,i)=>identify({kind:'ui',key:'limit-type-'+i,en})));
 const p=await plan({build:'one',rows:[a,b,c]},{build:'one',rows:[]},{},{},{limit:1});
 assert.deepEqual(p.deferred.map(r=>r.status),['BATCH_LIMIT','MANUAL_REVIEW']);
});

test('fresh inventory does not infer again for valid sealed results awaiting manual finalization',async()=>{
 const [a,b]=await Promise.all(['Damage +2','Damage +3'].map((en,i)=>identify({kind:'ui',key:'retained-'+i,en})));
 const game={build:'one',rows:[a,b]},wiki={build:'one',rows:[]};
 const old=await plan(game,wiki,{});
 const work=await assemble(old,[{id:old.pending[0].id,ko:'피해 +2',status:'MODEL_VERIFIED'}]);
 const retained=work.rows.map(({id,sourceHash,baseline,ko})=>({id,sourceHash,baseline,ko}));
 const fresh=await plan(game,wiki,{},{},{retained});
 assert.deepEqual(fresh.pending.map(r=>r.source),['Damage +3']);
 assert.equal(fresh.deferred[0].status,'VERIFIED_AWAITING_FINALIZATION');
 const changed=await identify({kind:'ui',key:a.key,en:'Damage +4'});
 const next=await plan({build:'two',rows:[changed,b]},{build:'two',rows:[]},{},{},{retained});
 assert.deepEqual(next.pending.map(r=>r.source),['Damage +4','Damage +3']);
 const bad=await plan(game,wiki,{},{},{retained:[{...retained[0],ko:'피해 +99'}]});
 assert.equal(bad.pending.length,2);
 const awaitingReview=await plan(game,wiki,{},{},{retained:[{id:a.id,sourceHash:a.sourceHash,baseline:null,status:'REVIEW_REQUIRED'}]});
 assert.deepEqual(awaitingReview.pending.map(r=>r.source),['Damage +3']);
 assert.equal(awaitingReview.deferred[0].status,'REVIEW_AWAITING_FINALIZATION');
});

test('no-op inventory does not require another finalization scan',async()=>{
 const p=await plan({build:'one',rows:[]},{build:'one',rows:[]},{},{},{publicationRequired:false});
 assert.equal(p.needsFinalization,false);
 const q=await plan({build:'one',rows:[]},{build:'one',rows:[]},{},{},{publicationRequired:true});
 assert.equal(q.needsFinalization,true);
});
