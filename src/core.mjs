// Read static string maps without executing game JavaScript.
const ident = '[A-Za-z_$][\\w$]*';
const escapeRegExp = s => s.replace(/[.*+?^$\x7b\x7d()|[\]\\]/g, '\\$&');
function decodeString(token) {
  return token.slice(1,-1).replace(/\\(?:u\{[\da-fA-F]+\}|u[\da-fA-F]{4}|x[\da-fA-F]{2}|\r\n|[\s\S])/g, esc=>{
    const body=esc.slice(1);
    if(body.startsWith('u{'))return String.fromCodePoint(parseInt(body.slice(2,-1),16));
    if(/^[ux][\da-fA-F]+$/.test(body))return String.fromCharCode(parseInt(body.slice(1),16));
    if(body==='\r\n'||body==='\n'||body==='\r')return '';
    return ({n:'\n',r:'\r',t:'\t',b:'\b',f:'\f',v:'\v','0':'\0'})[body]??body;
  });
}
export function readMap(code, start) {
  const tok = /\s*(?:"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|[$_\p{ID_Start}][$\p{ID_Continue}]*|[{}:,])/uy;
  tok.lastIndex = start;
  function next() {
    const pos = tok.lastIndex;
    const m = tok.exec(code);
    if (!m) throw Error('Unsupported static map syntax at '+pos);
    return m[0].trim();
  }
  const result = Object.create(null);
  if (next() !== '{') throw Error('Expected map');
  let key = next();
  while (key !== '}') {
    if (/^["']/.test(key)) key = decodeString(key);
    else if (!/^[$_\p{ID_Start}][$\p{ID_Continue}]*$/u.test(key)) throw Error('Invalid key');
    if (next() !== ':') throw Error('Expected colon');
    const value = next();
    if (!/^["']/.test(value)) throw Error('Expected string value');
    result[key] = decodeString(value);
    const sep = next();
    if (sep === '}') break;
    if (sep !== ',') throw Error('Expected comma');
    key = next();
  }
  return {map:result,end:tok.lastIndex};
}
function findMap(code,id) {
  const re = new RegExp('(?:\\bconst\\s+|\\blet\\s+|\\bvar\\s+|,)'+escapeRegExp(id)+'\\s*=\\s*\\{','g');
  for (const m of code.matchAll(re)) {
    try {
      const parsed = readMap(code,m.index+m[0].lastIndexOf('{'));
      if (Object.keys(parsed.map).length >= 100) return parsed;
    } catch {}
  }
  throw Error('Language map not found: '+id);
}
// Read the latest published English news without running the game bundle.
export function readNewsReleases(files) {
  const matches=[];
  for(const {content:code} of files){
    if(typeof code!=='string')continue;
    for(const match of code.matchAll(/=\s*(`(?:\\[\s\S]|[^\\`])*`)/g)){
      const token=match[1];
      if(!token.startsWith('`# Changelog')||!token.includes('English version of CHANGELOG.md'))continue;
      if(/(?<!\\)\$\{/.test(token))throw Error('Dynamic news source');
      matches.push(decodeString(token));
    }
  }
  if(matches.length!==1)throw Error('English news source not found or ambiguous');
  const releases=[];
  let title=null, parts=[], bullet=null, inList=false;
  const add=source=>{
    // The game's renderer wraps inline code and bold in separate text nodes.
    for(const part of source.split(/`([^`]+)`|\*\*([^*]+)\*\*/g)){
      const value=part?.replace(/\s+/g,' ').trim();
      if(value&&/\p{L}/u.test(value))parts.push(value);
    }
  };
  const flush=()=>{if(bullet!==null){const tag=/^\[([^\]]+)\]\s*/.exec(bullet);if(tag){add(tag[1]);add(bullet.slice(tag[0].length));}else add(bullet);bullet=null;}};
  const finish=()=>{flush();if(title&&!/^(unreleased|for the next push|sin publicar|para el siguiente push|未發布|下次推送)$/i.test(title)){releases.push({title,rows:[...new Set(parts)].map(key=>({kind:'news',key,en:key}))});}title=null;parts=[];inList=false;};
  for(const line of matches[0].split(/\r?\n/)){
    const d=line.trimEnd();
    if(d.startsWith('## ')){finish();title=d.slice(3).trim();add(title);continue;}
    if(!title)continue;
    if(d.startsWith('### ')){flush();inList=false;add(d.slice(4).trim());}
    else if(d.startsWith('- ')){flush();inList=true;bullet=d.slice(2).trim();}
    else if(bullet!==null&&/^\s+\S/.test(line))bullet+=' '+d.trim();
    else if(d.trim()){if(!inList)add(d.trim());}
    else flush();
  }
  finish();
  if(!releases.length||releases[0].rows.length<2)throw Error('No published news');
  return releases;
}
// Read story speaker definitions, including the arrays spread into the speaker map.
export function extractStoryNames(source) {
  const names=new Set();
  const identifier='[A-Za-z_$][\\w$]*';
  const literal=String.raw`("(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*')`;
  const collect=body=>{
    for(const m of body.matchAll(new RegExp('\\bname\\s*:\\s*'+literal+'\\s*,\\s*color\\s*:','g')))names.add(decodeString(m[1]));
  };
  // Skip quoted strings while locating the end of the observed static object/array.
  const block=(start,open,close)=>{
    let depth=0,quote=null;
    for(let i=start;i<source.length;i++){
      const c=source[i];
      if(quote){if(c==='\\')i++;else if(c===quote)quote=null;continue;}
      if(c==='"'||c==="'"||c.charCodeAt(0)===96){quote=c;continue;}
      if(c===open)depth++;
      if(c===close&&--depth===0)return source.slice(start,i+1);
    }
    throw Error('Unterminated story definition');
  };
  for(const m of source.matchAll(/(?:\b[\w$]+\s*\(\s*this\s*,\s*["']speakers["']\s*,\s*|this\.speakers\s*=\s*)\{/g)){
    const body=block(m.index+m[0].lastIndexOf('{'),'{','}');
    collect(body);
    const arrays=new Set();
    for(const spread of body.matchAll(new RegExp('Object\\.fromEntries\\(\\s*(this\\.)?('+identifier+')\\.map\\(','g'))){
      let id=spread[2];
      if(spread[1]){
        const before=source.slice(0,m.index);
        const init=[...before.matchAll(new RegExp('\\b[\\w$]+\\(\\s*this\\s*,\\s*["\\x27]'+escapeRegExp(id)+'["\\x27]\\s*,\\s*('+identifier+')\\.filter\\(','g'))].at(-1);
        if(!init)throw Error('Unresolved story speaker array: '+id);
        id=init[1];
      }
      arrays.add(id);
    }
    for(const id of arrays){
      const declarations=[...source.matchAll(new RegExp('(?:\\b(?:const|let|var)\\s+|,)\\s*'+escapeRegExp(id)+'\\s*=\\s*\\[','g'))].filter(x=>x.index<m.index);
      const def=declarations.at(-1);
      if(!def)throw Error('Story speaker array not found: '+id);
      collect(block(def.index+def[0].lastIndexOf('['),'[',']'));
    }
  }
  return [...names];
}

// Multilingual object literals and five-language inline calls bypass the
// central language table. Extract only structurally explicit translations.
export function extractInlineTranslations(code){
  const literal=String.raw`("(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*')`;
  const rows=[];
  const objects=new RegExp('\\bes\\s*:\\s*'+literal+'\\s*,\\s*en\\s*:\\s*'+literal,'g');
  for(const m of code.matchAll(objects)){
    const key=decodeString(m[1]),en=decodeString(m[2]);
    if(key.trim()&&en.trim())rows.push({kind:'ui',key,en});
  }
  const calls=new RegExp('\\b[\\w$]+\\s*\\(\\s*'+Array(5).fill(literal).join('\\s*,\\s*')+'\\s*\\)','g');
  for(const m of code.matchAll(calls)){
    const [key,en,zh,pt,ja]=m.slice(1).map(decodeString);
    // Recognize the actual five-locale call convention, not arbitrary calls.
    if(!key.trim()||!en.trim()||!/\p{Script=Han}/u.test(zh)||!/[ぁ-ゖァ-ヺ\p{Script=Han}]/u.test(ja))continue;
    rows.push({kind:'ui',key,en});
  }
  return rows;
}

export function extractSnapshot(files) {
  const js=files.filter(f=>/\.m?js$/i.test(new URL(f.url).pathname) && typeof f.content==='string');
  const builds=new Set(js.map(f=>f.content.match(/RO Survivors[^*\n]*?Build\s+([0-9a-f]{7,64})\b/i)?.[1]).filter(Boolean));
  if(builds.size!==1) throw Error('Game build absent or inconsistent');
  const uiByKey=new Map(),names=new Set();
  let tableCount=0;
  for (const {content:code} of js) {
    const matches=code.matchAll(new RegExp('\\bes\\s*:\\s*null\\s*,\\s*en\\s*:\\s*('+ident+')\\s*,\\s*"zh-TW"\\s*:\\s*('+ident+')\\s*,\\s*"pt-BR"\\s*:\\s*('+ident+')\\s*,\\s*ja\\s*:\\s*('+ident+')','g'));
    for(const m of matches){
    // JH-style fallback tables reuse the actual English map for other
    // languages; they contribute no independent sources.
    if(m[1]==='null'){
      const others=[...new Set(m.slice(2).filter(id=>id!=='null'))];
      if(others.length===0||others.length===1&&[...code.matchAll(new RegExp('\\bes\\s*:\\s*null\\s*,\\s*en\\s*:\\s*'+escapeRegExp(others[0])+'\\s*,','g'))].length)continue;
      throw Error('Unresolved fallback language selector');
    }
    if(m.slice(1).includes('null'))throw Error('Partial language-table definition: '+m[0]);
    tableCount++;
    const maps=m.slice(1).map(id=>findMap(code,id));
    const keys=new Set(maps.flatMap(x=>Object.keys(x.map)));
    for(const key of keys){
      const en=maps[0].map[key]??null,old=uiByKey.get(key);
      if(old!==undefined&&old!==null&&en!==null&&old!==en)throw Error('Conflicting English language-table key: '+key);
      if(old==null)uiByKey.set(key,en);
    }
    for(const map of maps){
      const following=code.slice(map.end,map.end+100).match(new RegExp('^\\s*,\\s*'+ident+'\\s*=\\s*\\{'));
      if(!following) throw Error('Adjacent name map not found');
      const next=readMap(code,map.end+following[0].lastIndexOf('{'));
      if(Object.keys(next.map).length<100) throw Error('Unexpected name map size');
      for(const key of Object.keys(next.map)) names.add(key);
    }
    }
  }
  if(!tableCount)throw Error('Unsupported game language-table layout');
  const keys=new Set(uiByKey.keys());
  const ui=[...uiByKey].sort(([a],[b])=>a<b?-1:a>b?1:0).map(([key,en])=>({kind:'ui',key,en}));
  // MATK and additional static names may be in any reachable bundle.
  if(!keys.has('MATK')&&js.some(({content})=>/\[\s*"MATK"\s*,/.test(content)))ui.push({kind:'ui',key:'MATK',en:'MATK'});
  for(const {content:code} of js)for(const m of code.matchAll(/\b[A-Za-z_$][\w$]*\(\{id:"([^"]+)",name:"([^"]+)"/g))names.add(m[2]);
    // Stat affixes are literal name suffixes outside the normal language table.
    for(const {content:source} of js){
      for(const match of source.matchAll(/\b(?:str|agi|vit|int|dex|luk)\s*:\s*\{\s*bonus\s*:\s*[\w$]+\s*,\s*suffix\s*:\s*"([^"]+)"/g))names.add(match[1]);
    }
    // Story actors can bypass the shared language table. Reuse an existing UI key when present.
    for(const {content:source} of js)for(const name of extractStoryNames(source))if(!keys.has(name))names.add(name);
    // The resource manifest contains the original item and card names.
    for(const f of files){
      if(!/\/manifest\.json$/i.test(new URL(f.url).pathname)) continue;
      const manifest=JSON.parse(f.content);
      for(const section of [manifest.items,manifest.cards]){
        for(const item of Object.values(section??{})) if(typeof item?.name==='string') names.add(item.name);
      }
    }
    // Keep each distinct English inline source once. Spanish aliases are
    // reconstructed from the current game, never saved as a raw source dump.
    const inline=new Map();
    for(const {content:code} of js)for(const {key,en} of extractInlineTranslations(code)){
      if(uiByKey.get(key)===en||key===en&&names.has(key))continue;
      const row=inline.get(en)??{kind:'inline',key:en,en,aliases:[]};
      if(key!==en&&!row.aliases.includes(key))row.aliases.push(key);
      inline.set(en,row);
    }
    let latestNews=[],newsHistory=[],newsRelease=null,newsScanFailed=false;
    try {
      const releases=readNewsReleases(js);
      newsRelease=releases[0].title;
      latestNews=releases[0].rows;
      const latestKeys=new Set(latestNews.map(row=>row.key));
      newsHistory=[...new Map(releases.slice(1).flatMap(release=>release.rows).filter(row=>!latestKeys.has(row.key)).map(row=>[row.key,row])).values()];
    } catch {newsScanFailed=true;}
    return {build:[...builds][0],rows:[...ui,...[...names].sort().map(key=>({kind:'name',key,en:key})),...latestNews,...inline.values()],newsHistory,newsRelease,newsScanFailed,tableCount,inlineCount:inline.size};
}
export async function sha256(value){
  const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(value));
  return Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
}
export const placeholders = s => [...s.matchAll(/\{\w+\}/g)].map(x=>x[0]).sort();
export const samePlaceholders = (a,b)=>JSON.stringify(placeholders(a))===JSON.stringify(placeholders(b));
export async function identify(row) {
  const source=row.en??row.key;
  return {...row,id:await sha256(row.kind+'\0'+row.key),sourceHash:await sha256(source)};
}
// Only supplemental inline sources may reuse a unique exact-source
// approval from another scope. Contextual table IDs retain strict matching.
export function approvedSourceIndex(records){
 const index=new Map();
 for(const r of Object.values(records)){
  const prev=index.get(r.sourceHash);
  if(prev===undefined)index.set(r.sourceHash,r);
  else if(prev!==null&&prev.ko!==r.ko)index.set(r.sourceHash,null);
 }
 return index;
}
export function resolvedRecord(row,records,index){
 const direct=records[row.id];
 if(direct)return direct;
 return row.kind==='inline'?index.get(row.sourceHash)??undefined:undefined;
}
export async function worklist(snapshot, records={}) {
  const index=approvedSourceIndex(records);
  return Promise.all(snapshot.rows.map(async row=>{
    const r=await identify(row),old=resolvedRecord(r,records,index);
    const status=old?(old.sourceHash===r.sourceHash?'translated':'changed'):'missing';
    const draft=old?.ko??'';
    return {...r,status,ko:draft,approved:status==='translated'};
  }));
}
export function compare(rows, records) {
  let missing=0,changed=0;
  const index=approvedSourceIndex(records);
  for(const row of rows){
    const entry=resolvedRecord(row,records,index);
    if(!entry) missing++;
    else if(entry.sourceHash!==row.sourceHash) changed++;
  }
  return {missing,changed,hasMissing:missing+changed>0};
}
export function validateRecords(data){
  if(data?.schema!==1||typeof data.version!=='string'||!data.entries||Array.isArray(data.entries)||typeof data.entries!=='object')throw Error('Invalid dictionary');
  for(const [key,v] of Object.entries(data.entries)){
    if(!/^[a-f0-9]{64}$/.test(key)||!v||! /^[a-f0-9]{64}$/.test(v.sourceHash)||typeof v.ko!=='string'||!v.ko.trim()||!Array.isArray(v.placeholders)||JSON.stringify(placeholders(v.ko))!==JSON.stringify(v.placeholders)) throw Error('Invalid translation: '+key);
  }
  return data;
}

 // Wiki strings are separate from the game's shared language table. Store only
 // the source hash and translated value; do not publish the raw source dump.
export function wikiTranslationLookup(pack){
  const result=Object.create(null);
  for(const entry of Object.values(pack?.entries??{})){
    if(entry.scope==='wiki')result[entry.sourceHash]=entry.ko;
  }
  return result;
}
export function createWikiTranslator(entries,labels={}){
  const cache=new Map(),reverse=new Map(),byInitial=new Map(),templates=[];
  const norm=s=>s.trim().replace(/\s+/g,' ');
  // The native Korean language table may translate whole strings or individual
  // labels before the wiki renders. Recover only candidates backed by an
  // approved full source hash; never translate a fragment by guessing.
  for(const [source,ko] of Object.entries(labels)){
    if(typeof ko!=='string'||!/[A-Za-z]/.test(source)||/[가-힣]/.test(source)||(!/[가-힣]/.test(ko)&&!(/\{\w+\}/.test(ko)&&ko!==source)))continue;
    const key=norm(ko),original=norm(source);
    if(!key||!original)continue;
    // Native formatters substitute numeric placeholders before writing the DOM.
    // Match the Korean template and restore the original placeholder ordering.
    if(/\{\w+\}/.test(key)||/\{\w+\}/.test(original)){
      if(!samePlaceholders(key,original))continue;
      const parts=key.split(/(\{\w+\})/g),names=[];
      const pattern=parts.map((part,i)=>{
        if(i%2===0)return escapeRegExp(part);
        names.push(part);
        return '([+-]?\\d+(?:[.,]\\d+)?)';
      }).join('');
      if(names.length&&names.length<=12&&parts.some((p,i)=>i%2===0&&/[A-Za-z가-힣]/.test(p))){
        templates.push({pattern:new RegExp('^'+pattern+'$'),names,original});
      }
      continue;
    }
    if(!reverse.has(key)){
      reverse.set(key,new Set());
      const bucket=byInitial.get(key[0])??[];
      bucket.push(key);byInitial.set(key[0],bucket);
    }
    reverse.get(key).add(original);
  }
  for(const bucket of byInitial.values())bucket.sort((a,b)=>b.length-a.length);
  const LIMIT=256;
  function templateCandidates(value){
    const out=new Set();
    if(!/\d/.test(value))return out;
    for(const {pattern,names,original} of templates){
      const match=pattern.exec(value);
      if(!match)continue;
      const values=new Map();
      let valid=true;
      for(let i=0;i<names.length;i++){
        const name=names[i],v=match[i+1];
        if(values.has(name)&&values.get(name)!==v){valid=false;break;}
        values.set(name,v);
      }
      if(!valid)continue;
      const restored=original.replace(/\{\w+\}/g,name=>values.get(name)??name);
      out.add(restored);
      if(out.size>LIMIT)return null;
    }
    return out;
  }
  function numericCandidates(value){
    // Equipment and pet tooltips join independent effects with a middle dot.
    // Preserve separators, stars and numeric values; require the final hash.
    const parts=value.split(/( · | → )/);
    let combinations=[''];
    for(let i=0;i<parts.length;i+=2){
      const part=parts[i],prefix=part.startsWith('★ ')?'★ ':'',body=part.slice(prefix.length);
      const restored=templateCandidates(body);
      if(restored===null)return null;
      const options=new Set([body,...(reverse.get(body)??[]),...restored]);
      if(combinations.length*options.size>LIMIT)return null;
      combinations=combinations.flatMap(start=>[...options].map(option=>start+(i?parts[i-1]:'')+prefix+option));
    }
    const whole=templateCandidates(value);
    if(whole===null)return null;
    const result=new Set([...whole,...combinations]);
    // Some native descriptions omit the final period in wiki rendering.
    for(const candidate of [...result]){
      if(candidate===value)continue;
      result.add(candidate.endsWith('.')?candidate.slice(0,-1):candidate+'.');
      if(result.size>LIMIT)return null;
    }
    return result;
  }
  async function approved(candidates,normalized){
    const results=new Set();
    for(const candidate of new Set(candidates)){
      if(candidate===normalized)continue;
      const hash=await sha256(candidate);
      if(Object.hasOwn(entries,hash))results.add(entries[hash]);
      if(results.size>1)return {ambiguous:true};
    }
    return {value:results.size===1?[...results][0]:undefined};
  }
  async function resolve(normalized){
    const direct=await sha256(normalized);
    if(Object.hasOwn(entries,direct))return entries[direct];
    if(!/[가-힣]/.test(normalized)&&!/\d/.test(normalized))return undefined;
    // Whole-string translations are more specific than fragment recovery.
    const exact=reverse.get(normalized);
    if(exact){
      if(exact.size>256)return undefined;
      const result=await approved(exact,normalized);
      if(result.ambiguous||result.value!==undefined)return result.value;
    }
    const numeric=numericCandidates(normalized);
    if(numeric===null)return undefined;
    const restored=await approved(numeric,normalized);
    if(restored.ambiguous||restored.value!==undefined)return restored.value;
    // Match the longest known native label at each position, including
    // unquoted names, stat labels and partially translated descriptions.
    const segments=[];
    for(let i=0;i<normalized.length;){
      const key=byInitial.get(normalized[i])?.find(k=>normalized.startsWith(k,i));
      if(!key){i++;continue;}
      segments.push({start:i,key});
      i+=key.length;
    }
    if(!segments.length)return undefined;
    const rebuild=choose=>{
      let value='',offset=0;
      for(const {start,key} of segments){
        value+=normalized.slice(offset,start)+choose(key);
        offset=start+key.length;
      }
      return value+normalized.slice(offset);
    };
    let count=1;
    for(const {key} of segments)count*=1+reverse.get(key).size;
    if(segments.length<=8&&count<=LIMIT){
      let candidates=[''],offset=0;
      for(const {start,key} of segments){
        candidates=candidates.flatMap(prefix=>[key,...reverse.get(key)].map(option=>prefix+normalized.slice(offset,start)+option));
        offset=start+key.length;
      }
      return (await approved(candidates.map(prefix=>prefix+normalized.slice(offset)),normalized)).value;
    }
    // Long prose can repeat the same native label many times. Apply a
    // consistent reverse choice per distinct label instead of branching at
    // every occurrence. Never accept an unapproved hash or conflicting result.
    const keys=[...new Set(segments.map(({key})=>key))];
    const originalCount=keys.reduce((n,key)=>n*reverse.get(key).size,1);
    const optionalCount=keys.reduce((n,key)=>n*(1+reverse.get(key).size),1);
    if(originalCount>LIMIT)return undefined;
    const includeIdentity=optionalCount<=LIMIT;
    let assignments=[new Map()];
    for(const key of keys){
      const options=includeIdentity?[key,...reverse.get(key)]:[...reverse.get(key)];
      assignments=assignments.flatMap(map=>options.map(option=>new Map([...map,[key,option]])));
    }
    return (await approved(assignments.map(map=>rebuild(key=>map.get(key))),normalized)).value;
  }
  return async value=>{
    if(typeof value!=='string'||!value.trim())return undefined;
    const normalized=norm(value);
    if(!cache.has(normalized)){
      if(cache.size>=4096)cache.clear();
      cache.set(normalized,resolve(normalized));
    }
    return cache.get(normalized);
  };
}
