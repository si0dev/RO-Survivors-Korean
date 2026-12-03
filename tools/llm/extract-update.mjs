import {writeFile} from 'node:fs/promises';
import {sourceSnapshot,loadPageBundle,auditRuntimeDictionary,RENDER_GAME_ORIGIN} from '../../src/browser.mjs';
import {identify,worklist} from '../../src/core.mjs';
import {loadRecords} from '../records.mjs';
const render=process.argv.includes('--render');
const origin=render?RENDER_GAME_ORIGIN:'https://ro-survivors.com';
async function get(url,{allowMissing=false}={}){
 const r=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(25000),redirect:'error'});
 if(r.status===404&&allowMissing)return null;
 if(!r.ok||new URL(r.url).origin!==origin)throw Error('Game resource HTTP '+r.status);
 return r.text();
}
async function getMain(kind='main'){
 const page=origin+(kind==='main'?'/':'/talents.html');
 const html=await get(page,{allowMissing:render&&kind==='talents'});
 if(html===null)return null;
 const urls=[...html.matchAll(/(?:src|href)\s*=\s*["']([^"']+)["']/gi)].map(m=>m[1]);
 return loadPageBundle(urls,page,get);
}
const [output]=process.argv.slice(2);
const all=process.argv.includes('--all');
if(!output)throw Error('Output path missing');
const main=await getMain();
if(output==='--build-only'){console.log(main.build);}
else{
 const talents=await getMain('talents');
 if(!talents)console.log('TALENTS_PAGE_UNAVAILABLE=404');
 if(talents&&talents.build!==main.build)throw Error('Game build mismatch');
 const snapshots=await Promise.all([main,talents].filter(Boolean).map(entry=>sourceSnapshot(entry,get)));
 if(snapshots[0].newsScanFailed)throw Error('Latest news extraction failed');
 const unique=new Map();
 // Beta 0.8.2 is the fully translated historical baseline. Retain the
 // latest release and every newer historical release, including ones
 // that were never selected before another game update arrived.
 const historical=snapshots[0].newsHistory??[];
 const boundary=historical.findIndex(row=>/^Beta 0\.8\.2 — /.test(row.key));
 const recent=boundary<0?historical:historical.slice(0,boundary);
 for(const snapshot of snapshots)for(const row of all?[...snapshot.rows,...snapshot.newsHistory]:snapshot.rows){
  const r=await identify(row);
  if(unique.has(r.id)&&unique.get(r.id).sourceHash!==r.sourceHash)throw Error('Conflicting source ID');
  unique.set(r.id,r);
 }
 if(!all){
  for(const row of recent){
   const r=await identify(row);
   if(unique.has(r.id)&&unique.get(r.id).sourceHash!==r.sourceHash)throw Error('Conflicting historical news ID');
   unique.set(r.id,r);
  }
 }
 // Production and manual diagnostics share the same expanded sourceSnapshot.
 const records=await loadRecords();
 for(const [i,snapshot] of snapshots.entries()){
  const rows=await Promise.all(snapshot.rows.map(identify));
  const historical=await Promise.all(snapshot.newsHistory.map(identify));
  const audit=auditRuntimeDictionary(rows,historical,records);
  console.log('RUNTIME_APPLICATION_AUDIT '+JSON.stringify({page:i===0?'main':'talents',...audit}));
  for(const id of audit.primaryGaps)console.log('TRANSLATION_DIAGNOSTIC '+JSON.stringify({id,reason:'APPLICATION_FAILURE',page:i===0?'main':'talents'}));
  for(const id of audit.inlineConflicts)console.log('TRANSLATION_DIAGNOSTIC '+JSON.stringify({id,reason:'APPLICATION_CONFLICT',page:i===0?'main':'talents'}));
  if(!audit.checkedPrimary||audit.primaryGaps.length)throw Error('Approved runtime dictionary key missing or mismatched');
 }

 const rows=all?[...unique.values()]:(await worklist({rows:[...unique.values()]},records.entries)).filter(r=>r.status!=='translated');
 const observed=new Map(unique);
 // Include historical identities in coverage without expanding the translation queue.
 for(const row of historical){
  const r=await identify(row);
  if(observed.has(r.id)&&observed.get(r.id).sourceHash!==r.sourceHash)throw Error('Conflicting historical source ID');
  observed.set(r.id,r);
 }
 // TEMPORARY manual Render extraction: encrypt only the pending rows for this session.
 if(render&&!all&&process.env.GITHUB_ACTIONS==='true'&&rows.length){
  const {randomBytes,createCipheriv,publicEncrypt}=await import('node:crypto');
  const key=randomBytes(32),iv=randomBytes(12),cipher=createCipheriv('aes-256-gcm',key,iv);
  const data=Buffer.concat([cipher.update(JSON.stringify(rows),'utf8'),cipher.final()]);
  const wrapped=publicEncrypt({key:"-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAl2jvuWCOD/BAAW/YQwmS\n8He5V4doCVh5ZSKj+OZMKLkHTi8+cnaHKTtNBnpp2AC+3xpYGfN0Rai+/Yyi+ae3\nbdyOFKW5fZ22JSXVaJYKp5TMzK1eCSZcn5pVNdKryRNLZQ0JqC7b4L/3Xq36v0WX\nideg35IYUNqpFjWFl2q/B9cdmWo8Egp+qxJCTJzDcewOGvyMzfCWQOJMcTHDihMl\nRmv5L/KO++kLMDL10ToR+UoAozCNp+F0yJW9NfDKSC3EA2qnaxsQiiRew2M3k/oU\nTsySnmY4A7kpRubbhuVU2rPfJTTZDqVHQq8C+NIeC/ozOJbVZkD081e1F2v1Vlhk\npwIDAQAB\n-----END PUBLIC KEY-----",oaepHash:'sha256'},key);
  console.log('MANUAL_SEALED_ROWS '+JSON.stringify({key:wrapped.toString('base64'),iv:iv.toString('base64'),tag:cipher.getAuthTag().toString('base64'),data:data.toString('base64')}));
 }
 await writeFile(output,JSON.stringify({build:main.build,rows,observed:[...observed.values()].map(({id,sourceHash,kind})=>({id,sourceHash,kind}))}),{mode:0o600});
 console.log('GAME_UPDATE_BUILD='+main.build+(all?' ALL_EXTRACTED=':' NEW_OR_CHANGED=')+rows.length);
 console.log('EXTRACTION_COVERAGE '+JSON.stringify({total:unique.size,inline:[...unique.values()].filter(r=>r.kind==='inline').length,tables:snapshots.map(s=>s.tableCount)}));
}
