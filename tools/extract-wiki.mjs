import {chromium} from 'playwright';
import {createHash} from 'node:crypto';
import {readFile,writeFile} from 'node:fs/promises';
import {loadRecords} from './records.mjs';
import {identify} from '../src/core.mjs';
import {loadPageBundle,RENDER_GAME_ORIGIN} from '../src/browser.mjs';
import {retryWikiScan,wikiFailureCode} from './wiki-scan-retry.mjs';

const origin=process.argv.includes('--render')?RENDER_GAME_ORIGIN:'https://ro-survivors.com';
const browser=await chromium.launch({headless:true,args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const sha=s=>createHash('sha256').update(s).digest('hex');
const verify=process.argv.includes('--verify');
const privateDetails=process.env.GITHUB_ACTIONS!=='true';
const all=process.argv.includes('--all');
const outputIndex=process.argv.indexOf('--output');
const output=outputIndex===-1?null:process.argv[outputIndex+1];
if(outputIndex!==-1&&!output)throw Error('Missing wiki output path');
async function scanWiki(korean=false,mark=()=>{}){
 mark('page-open');
 const page=await browser.newPage({locale:'en-US'});
 try{
 if(korean){
  const assets=Object.fromEntries(await Promise.all(['manifest.json','ko.json','ro-ko.meta.js','ro-ko.user.js'].map(async name=>[name,await readFile('dist/'+name,'utf8')])));
  await page.route('https://raw.githubusercontent.com/si0dev/RO-Survivors-Korean/translation-data/**',async route=>{
   const name=new URL(route.request().url()).pathname.split('/').pop();
   if(!Object.hasOwn(assets,name))return route.abort();
   await route.fulfill({body:assets[name],contentType:name.endsWith('.json')?'application/json':'text/javascript',headers:{'access-control-allow-origin':'*'}});
  });
  await page.addInitScript({content:"localStorage.setItem('ro-survivors:settings',JSON.stringify({lang:'en'}));\n"+assets['ro-ko.user.js']});
 }else await page.addInitScript(()=>{localStorage.setItem('ro-survivors:settings',JSON.stringify({lang:'en'}));});
 let errorFrame=null;
 const responseSummary={manifest:[],failed:[],jsonErrors:0};
 page.on('response',r=>{
  try{
   const u=new URL(r.url());
   if(u.origin!==origin)return;
   if(u.pathname==='/assets/manifest.json')responseSummary.manifest.push(r.status());
   if(r.status()>=400&&/\.json$/i.test(u.pathname))responseSummary.jsonErrors++;
  }catch{}
 });
 page.on('requestfailed',r=>{
  const type=r.resourceType(),err=r.failure()?.errorText??'';
  if(responseSummary.failed.length<25)responseSummary.failed.push({type,error:/^net::ERR_[A-Z_]+$/.test(err)?err:'redacted'});
 });
 page.on('pageerror',e=>{
  const match=String(e.stack??'').match(/(https:\/\/[^\s():]+\/(?:chunks|build)\/[A-Za-z0-9._-]+\.js):(\d+):(\d+)/);
  if(match&&new URL(match[1]).origin===origin)errorFrame={url:match[1],line:Number(match[2]),column:Number(match[3])};
  if(privateDetails){console.log('PAGE ERROR '+e.message.slice(0,250));return;}
  const message=String(e.message??'');
  const safe=message.match(/^(?:Cannot read properties of (?:undefined|null) \(reading '[A-Za-z_$][\w$]*'\)|[\w$.]+ is (?:not defined|not a function))$/)?.[0];
  console.log('WIKI_PAGE_ERROR '+JSON.stringify({name:['TypeError','ReferenceError','SyntaxError','Error','RangeError'].includes(e.name)?e.name:'Other',detail:safe??'redacted'}));
 });
 await page.goto(origin+'/',{waitUntil:'domcontentloaded',timeout:60000});
 const button=page.locator('#wiki-btn');
 const dialog=page.locator('#npc-dialog');
 const wikiPanel=page.locator('#wiki');
 const nav=wikiPanel.locator('#wk-nav'), detail=wikiPanel.locator('#wk-detail');
 const wikiVisible=async()=>await wikiPanel.isVisible()&&await nav.isVisible()&&await detail.isVisible();
 async function dismissNotice(){
  if(!await dialog.isVisible())return false;
  const title=(await page.locator('#npc-name').textContent()??'').trim();
  const body=(await page.locator('#npc-text').textContent()??'').trim();
  const buttons=dialog.locator('#npc-options button');
  const labels=await buttons.allTextContents();
  console.log('STARTUP NOTICE '+JSON.stringify(privateDetails?{title,body:body.slice(0,500),labels}:{titleHash:sha(title),bodyHash:sha(body),buttonCount:labels.length}));
  if(title==='You now need an account'&&body==='You need an account to play RO Survivors. It is free and asks for no email.'&&labels.length===2&&labels.includes('I have an account')&&labels.includes('Create account')){
   // Choose the ordinary login view; never submit credentials or create an account.
   await buttons.getByText('I have an account',{exact:true}).click({noWaitAfter:true});
   await dialog.waitFor({state:'hidden',timeout:10000});
   return true;
  }
  if(!/^(no connection|disconnected|connection lost|sin conexión|server unavailable|maintenance|mantenimiento)$/i.test(title)||labels.length!==1||!/^(ok|accept|close|aceptar|cerrar)$/i.test(labels[0].trim()))throw Error('Unrecognized startup dialog; not dismissed');
  await buttons.first().click({noWaitAfter:true});
  await dialog.waitFor({state:'hidden',timeout:10000});
  return true;
 }
 mark('wiki-entry');
 await button.waitFor({state:'visible',timeout:90000});
 // Let the normal startup resource loader settle before opening the public wiki.
 if(origin===RENDER_GAME_ORIGIN)await page.waitForLoadState('networkidle',{timeout:30000}).catch(()=>{});
 if(korean){
  await dismissNotice();
  await page.waitForFunction(()=>!!window.__roKoLocal,null,{timeout:90000});
  const option='.sp-lang-list [data-lang="ko"], .opt-seg [data-lang="ko"]';
  await page.waitForFunction(selector=>!!document.querySelector(selector),option,{timeout:20000});
  await page.evaluate(selector=>document.querySelector(selector).click(),option);
  await page.waitForFunction(()=>window.__roKoLocal?.active()===true,null,{timeout:20000});
 }
 try {
  // Wiki is an in-page panel: wait for its actual UI, not unrelated navigation.
  for(let attempt=1;attempt<=3;attempt++){
   if(await wikiVisible())break;
   await dismissNotice();
   await button.waitFor({state:'visible',timeout:20000});
   try {
    await button.click({timeout:15000,noWaitAfter:true});
    await Promise.all([wikiPanel.waitFor({state:'visible',timeout:20000}),nav.waitFor({state:'visible',timeout:20000}),detail.waitFor({state:'visible',timeout:20000})]);
    break;
   } catch(error){
    if(await wikiVisible())break;
    const noticeVisible=await dialog.isVisible();
    console.log('WIKI OPEN RETRY '+JSON.stringify(privateDetails?{attempt,url:page.url(),noticeVisible,error:error.message.slice(0,300)}:{attempt,noticeVisible}));
    if(attempt===3)throw error;
   }
  }
 } catch(error) {
  if(privateDetails)console.log('WIKI OPEN DIAGNOSTIC '+JSON.stringify(await page.evaluate(()=>{
   const el=document.querySelector('#wiki-btn');
   if(!el)return {url:location.href,title:document.title,ready:document.readyState,button:false};
   const r=el.getBoundingClientRect();
   const top=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
   return {url:location.href,title:document.title,ready:document.readyState,button:true,rect:{x:r.x,y:r.y,width:r.width,height:r.height},disabled:el.disabled,hit:top?.tagName,hitId:top?.id,hitClass:String(top?.className??''),htmlLang:document.documentElement.lang,wikiPresent:!!document.querySelector('#wiki'),wikiVisible:!!document.querySelector('#wiki')?.getClientRects().length,dialogVisible:!!document.querySelector('#npc-dialog')?.getClientRects().length,dialogTitle:document.querySelector('#npc-name')?.textContent,dialogText:document.querySelector('#npc-text')?.textContent?.slice(0,500),dialogButtons:[...document.querySelectorAll('#npc-options button')].map(b=>b.textContent)};
  }).catch(e=>({error:e.message}))));
  throw error;
 }
 await wikiPanel.waitFor({state:'visible',timeout:20000});
 await nav.waitFor({state:'visible',timeout:20000});
 await detail.waitFor({state:'visible',timeout:20000});
 mark('navigation');
 // A visible but empty navigation container is not a ready wiki.
 await nav.locator('button[data-sec]').first().waitFor({state:'attached',timeout:15000}).catch(()=>{});
 if(await nav.locator('button[data-sec]').count()===0){
  console.log('WIKI_RESOURCE_DIAGNOSTIC '+JSON.stringify(responseSummary));
  if(errorFrame){
   try{
    const context=await page.evaluate(async frame=>{
     const response=await fetch(frame.url,{cache:'no-store'});if(!response.ok)return {status:response.status};
     const line=(await response.text()).split('\n')[frame.line-1]??'';
     const start=Math.max(0,frame.column-80),end=frame.column+80;
     const nearby=line.slice(start,end);
     const receivers=[...new Set([...nearby.matchAll(/\b([\w$]+(?:\.[\w$]+)*)\.items\b/g)].map(m=>m[1]))];
     return {line:frame.line,column:frame.column,receivers};
    },errorFrame);
    console.log('WIKI_ERROR_LOCATION '+JSON.stringify(context));
   }catch{console.log('WIKI_ERROR_LOCATION unavailable');}
  }
  console.log('WIKI_NAV_STRUCTURE '+JSON.stringify(await nav.evaluate(el=>({
   children:el.children.length,buttons:el.querySelectorAll('button').length,
   links:el.querySelectorAll('a').length,roles:el.querySelectorAll('[role=button],[role=tab]').length,
   dataAttributes:[...new Set([...el.querySelectorAll('*')].flatMap(n=>n.getAttributeNames().filter(a=>a.startsWith('data-'))))].sort().slice(0,30),
   textLength:el.textContent.trim().length
  }))));
 }
 const names=await nav.evaluate(el=>[...el.querySelectorAll('button[data-sec]')].map(x=>({id:x.dataset.sec,label:(x.querySelector('b')?.textContent||x.textContent||x.getAttribute('aria-label')||x.title||'').trim()})));
 const navigation={categories:names.length,unique:new Set(names.map(n=>n.id)).size,missingIds:names.filter(n=>!n.id).length,missingLabels:names.filter(n=>!n.label).length};
 console.log('WIKI_NAV_COVERAGE '+JSON.stringify(navigation));
 if(navigation.categories<20||navigation.unique!==navigation.categories||navigation.missingIds||navigation.missingLabels)throw Error('Incomplete or ambiguous wiki navigation');
 console.log('NAV '+JSON.stringify(privateDetails?names:{categories:names.length}));
 mark('build');
 const urls=await page.evaluate(()=>[...document.scripts].map(x=>x.src).filter(Boolean)
  .concat(performance.getEntriesByType('resource').map(x=>x.name)));
 const {build:currentBuild}=await loadPageBundle(urls,page.url(),url=>page.evaluate(async url=>{
  const r=await fetch(url,{redirect:'error'});if(!r.ok)throw Error('Game bundle HTTP '+r.status);
  return r.text();
 },url));
 const source=new Set(),views=new Map();
 const collect=async view=>{
  const texts=await page.evaluate(()=>{
   const out={};
   const norm=s=>s.trim().replace(/\s+/g,' ');
   const position=(node,root)=>{
    const path=[];
    while(node!==root){
     const parent=node.parentNode;
     if(!parent)throw Error('Detached wiki node');
     path.push([...parent.childNodes].indexOf(node));node=parent;
    }
    return root.id+'/'+path.reverse().join('/');
   };
   const skip='script,style,noscript,template,textarea,input,[contenteditable=true]';
   for(const root of document.querySelectorAll('#wk-nav,#wk-detail,#wk-search,#wk-close')){
    const walker=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
    while(walker.nextNode()){
     const n=walker.currentNode,p=n.parentElement;
     if(!p||p.closest(skip)||(!p.getClientRects().length&&!p.matches('option')))continue;
     const v=norm(n.nodeValue);if(v)out[position(n,root)]=v;
    }
    // Option text nodes are already included by the walker.
    for(const el of [root,...root.querySelectorAll('[title],[aria-label],[placeholder]')]){
     if(!el.getClientRects().length)continue;
     for(const key of ['title','aria-label','placeholder']){
      const v=norm(el.getAttribute(key)||'');if(v)out[position(el,root)+'@'+key]=v;
     }
    }
   }
   return out;
  });
  for(const t of Object.values(texts))if(/\p{L}/u.test(t))source.add(t);
  if(views.has(view))throw Error('Duplicate wiki view '+view);
  views.set(view,texts);
 };
 const settle=async()=>{await detail.waitFor({state:'visible'});await page.waitForTimeout(korean?500:180);};
 const covered=[];let tabCount=0;
 for(const [category,{id,label}] of names.entries()){
  mark('category',category+1);
  const item=nav.locator('button[data-sec='+JSON.stringify(id)+']');
  if(await item.count()!==1)throw Error('Missing or ambiguous category: '+label);
  await item.click();await settle();
  const seen=new Set();
  const attrs=['data-sjob','data-job','data-pane-tab'];
  async function scan(depth=0,path=[]){
   if(depth>attrs.length)throw Error('Unexpected wiki tab nesting');
   mark('collect',category+1,depth);
   await collect(JSON.stringify([id,...path]));
   for(let k=depth;k<attrs.length;k++){
    const attr=attrs[k];
    const values=await detail.locator('button['+attr+']').evaluateAll((els,attribute)=>els.filter(el=>el.getClientRects().length).map(el=>el.getAttribute(attribute)),attr);
    if(!values.length)continue;
    for(const value of [...new Set(values)]){
     const id=JSON.stringify([...path,attr,value]);if(seen.has(id))continue;seen.add(id);
     const t=detail.locator('button['+attr+'='+JSON.stringify(value)+']');
     if(await t.count()!==1)throw Error('Ambiguous wiki tab: '+id);
     mark('tab',category+1,k+1);
     await t.click();await settle();tabCount++;
     await scan(k+1,[...path,attr,value]);
    }
    break;
   }
  }
  await scan();
  console.log('CATEGORY '+JSON.stringify(privateDetails?{label,tabs:seen.size}:{tabs:seen.size}));
  covered.push(label);
 }
 mark('coverage');
 if(covered.length<20||tabCount<72||(!korean&&source.size<1700))throw Error('Incomplete wiki coverage');
 return {currentBuild,covered,tabCount,source,views};
 }finally{await page.close();}
}
const scan=language=>retryWikiScan(language,mark=>scanWiki(language==='ko',mark));
try{
 const {currentBuild,covered,tabCount,source,views}=await scan('en');
 const records=await loadRecords();
 const wiki=new Map(Object.values(records.entries).filter(v=>v.scope==='wiki').map(v=>[v.sourceHash,v.ko]));
 const hashes=new Set(),missing=[];
 for(const key of source){const hash=sha(key);hashes.add(hash);if(!wiki.has(hash))missing.push(await identify({kind:'wiki',key,en:key}));}
 console.log('WIKI SUMMARY '+JSON.stringify({build:currentBuild,categories:covered.length,tabs:tabCount,total:source.size,matched:source.size-missing.length,missing:missing.length}));
 if(covered.length<20||tabCount<72||source.size<1700)throw Error('Incomplete wiki coverage');
 const unmatched=Object.entries(records.entries).filter(([,r])=>r.scope==='wiki'&&!hashes.has(r.sourceHash));
 console.log('AUDIT '+JSON.stringify({build:currentBuild,scope:'wiki',unmatched:unmatched.length}));
 for(const [id,r] of unmatched)console.log('UNMATCHED '+JSON.stringify({id,sourceHash:r.sourceHash}));
 if(output){
  const allRows=await Promise.all([...source].map(key=>identify({kind:'wiki',key,en:key})));
  const rows=all?allRows:missing;
  await writeFile(output,JSON.stringify({build:currentBuild,rows,observed:allRows.map(({id,sourceHash,kind})=>({id,sourceHash,kind}))}),{mode:0o600});
  if(all)console.log('WIKI_ALL_EXTRACTED='+rows.length);
 }
 else for(const row of missing)console.log('WIKIROW '+JSON.stringify(privateDetails?row:{id:row.id,sourceHash:row.sourceHash}));
 if(verify){
  const korean=await scan('ko');
  if(korean.currentBuild!==currentBuild)throw Error('Game updated during wiki verification');
  let checked=0,unchanged=0,failed=0,structure=0;
  const norm=s=>s.trim().replace(/\s+/g,' ');
  for(const [view,english] of views){
   const actual=korean.views.get(view);
   if(!actual){structure++;console.log('WIKI_STRUCTURE '+JSON.stringify({view,reason:'missing view'}));continue;}
   for(const [position,en] of Object.entries(english)){
    if(!/\p{L}/u.test(en))continue;
    const hash=sha(en),expected=wiki.get(hash);
    if(expected===undefined)continue;
    checked++;
    if(norm(expected)===en)unchanged++;
    if(actual[position]===norm(expected))continue;
    failed++;
    if(actual[position]===undefined)structure++;
    console.log('WIKI_APPLY_FAILURE '+JSON.stringify(privateDetails?{view,position,sourceHash:hash,en,expected,actual:actual[position]??null,...(actual[position]===undefined?{nearby:Object.entries(actual).filter(([p])=>p.startsWith(position.split('/').slice(0,-2).join('/')+'/')).slice(0,12)}:{})}:{view,position,sourceHash:hash,missing:actual[position]===undefined,actualHash:actual[position]===undefined?null:sha(actual[position]),actualLength:actual[position]?.length??null,sourceLength:en.length,actualHasHangul:/[가-힣]/.test(actual[position]??'')}));
   }
  }
  for(const view of korean.views.keys())if(!views.has(view)){structure++;console.log('WIKI_STRUCTURE '+JSON.stringify({view,reason:'extra view'}));}
  console.log('WIKI_APPLY_SUMMARY '+JSON.stringify({build:currentBuild,views:views.size,checked,unchanged,failed,structure,missing:missing.length}));
  if(!checked||failed||structure)throw Error('Wiki application verification failed');
 }
} catch(error) {
 if(privateDetails)throw error;
 console.error('WIKI_EXTRACTION_OR_VERIFICATION_FAILED '+wikiFailureCode(error));
 process.exitCode=1;
} finally {await browser.close();}
