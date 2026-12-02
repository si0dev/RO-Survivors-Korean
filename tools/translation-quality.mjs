import {samePlaceholders} from '../src/core.mjs';
import {readFileSync} from 'node:fs';
const glossary=JSON.parse(readFileSync(new URL('./llm/approved-terms.json',import.meta.url),'utf8'));
const escapeTerm=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
export function requiredTerms(source){
 const names=Object.keys(glossary).sort((a,b)=>b.length-a.length);
 const pattern=new RegExp('(?<![\\p{L}\\p{N}_])(?:'+names.map(escapeTerm).join('|')+')(?![\\p{L}\\p{N}_])','giu');
 const terms={};
 for(const match of source.matchAll(pattern)){
  const key=names.find(k=>k.toLowerCase()===match[0].toLowerCase());
  terms[key]=glossary[key];
 }
 return terms;
}
// A conservative, explicit allowlist for intentional Latin text in Korean records.
// Do not silently approve unknown English words, even inside otherwise Korean sentences.
const tokens=new Set('ATK MATK HP SP STR AGI VIT INT DEX LUK MVP NPC PvP PVP AoE DPS EXP DEF MDEF ASPD FLEE HIT GS UI ID Lv RO VIP BGM FPS PC MP HUD URL OK MAX MIN CD AFK SFX RGB UTC WASD QWERTY ESC Esc Shift Ctrl Alt Enter Tab Space px RWC KP RMT VPN LB RB LT RT Start II III IV VI VII VIII IX XI XII'.split(' '));
const literals=[
 /(?<![A-Za-z0-9_])Ms008(?![A-Za-z0-9_])/g,
 /\bRO Survivors\b/g, /\bGravity Co\., Ltd\./g, /\bstudio DTDS\b/g,
 /\b(?:Safari|Tor|ko-KR)\b/g, /\b(?:Base|Job) Lv\b/g,
 /\b(?:Base|Job)\b/g, /\bnpm run extract\b/g, /\bfloor\(level \/ 5\)/g,
 /\bmax(?=\()/g, /[“"]Miss[”"]/g, /\/lv\b/g, /\/thx\b/g
];
export function untranslatedLatin(ko){
 let text=ko.replace(/\{\w+\}/g,'').replace(/<\/?(?:b|i|strong|em|br)\s*\/?>/g,'');
 for(const rule of literals)text=text.replace(rule,'');
 return [...new Set((text.match(/[A-Za-z]{2,}/g)??[]).filter(token=>!tokens.has(token)))];
}

// Only established Korean skill-name annotations may retain Han characters.
const hanja = /(?:아수라 패황권\(阿修羅覇凰拳\)|축기\(畜氣\)|연환전신장\(連環全身掌\)|맹룡과강\(猛龍誇强\)|탄지신통\(彈指神通\)|진검백파도\(眞劍百破道\)|궁신탄영\(弓身彈影\)|이화접목\(移花接木\)|홍염화\(紅炎華\)|나찰파황격\(羅刹破凰擊\)|침투경\(浸透勁\)|철사장\(鐵沙掌\)|금강불괴\(金剛不壞\)|육합권\(六合拳\))/gu;
export function untranslatedForeign(ko){
 const text=ko.replace(hanja,'').replace(/\{\w+\}/g,'');
 const other=text.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Cyrillic}\p{Script=Greek}]+|[A-Za-z\p{Script=Latin}]*[\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f][A-Za-z\p{Script=Latin}]*/gu)??[];
 return [...new Set([...untranslatedLatin(ko),...other])];
}

// The same final structural gate applies to manual imports and model results.
// Preserve the existing model contract's explicit numeric exceptions.
const numeric=/[+-]?\d+(?:\.\d+)?%?/g;
const statAbbreviations=/(?<![A-Za-z0-9_])(?:ATK|MATK|HP|SP|DEF|MDEF|STR|AGI|VIT|INT|DEX|LUK)(?![A-Za-z0-9_])/g;
const implicitNumbers=[
 [/\bonce per second\b/gi,/(?<![\d.+-])1\s*초/g],
 [/\bonce per second\b/gi,/(?<![\d.+-])1\s*회/g],
 [/\b(?:double|twice)\b/gi,/(?<![\d.+-])2\s*배/g],
 [/\b(?:one primary stat|at most one)\b/gi,/(?<![\d.+-])1\s*개/g],
 [/\bhalf per level of difference\b/gi,/(?<![\d.+-])1\s*당/g],
 [/\b(?:a|one) quarter\b/gi,/(?<![\d.+-])(?:4\s*분의\s*1|1\s*\/\s*4)(?!\d)/g],
 [/\bfirst minute\b/gi,/(?<![\d.+-])1\s*분(?!의)/g],
 [/\btwo columns\b/gi,/(?<![\d.+-])2\s*열/g]
];
function counts(values){
 const result=new Map();
 for(const value of values)result.set(value,(result.get(value)??0)+1);
 return result;
}
function compactAmountMatches(source,ko){
 const en=/^(\d+(?:\.\d+)?)([KMB])$/.exec(source.trim());
 const kr=/^(\d+(?:\.\d+)?)\s*(천|만|억)$/.exec(ko.trim());
 if(!en||!kr)return false;
 const amount=(match,multipliers)=>{
  const [whole,fraction='']=match[1].split('.');
  return [BigInt(whole+fraction)*multipliers[match[2]],10n**BigInt(fraction.length)];
 };
 const [a,b]=amount(en,{K:1000n,M:1000000n,B:1000000000n});
 const [x,y]=amount(kr,{'천':1000n,'만':10000n,'억':100000000n});
 return a*y===x*b;
}
// A release heading's spelled-out month is a date, not a new gameplay value.
const months='January February March April May June July August September October November December'.split(' ');
function numbersMatch(source,ko){
 const date=/ — (January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (\d{4})$/.exec(source);
 if(date){
  const expected=' — '+date[3]+'년 '+(months.indexOf(date[1])+1)+'월 '+Number(date[2])+'일';
  if(!ko.endsWith(expected))return false;
  source=source.slice(0,date.index);
  ko=ko.slice(0,-expected.length);
 }
 if(/^\d+(?:\.\d+)?[KMB]$/.test(source.trim()))return compactAmountMatches(source,ko);
 if(/\b1st level-up\b/i.test(source)&&ko.includes('첫 레벨 업')){
  source=source.replace(/\b1st level-up\b/gi,'');
  ko=ko.replaceAll('첫 레벨 업','');
 }
 const expected=counts(source.match(numeric)??[]),actual=counts(ko.match(numeric)??[]);
 for(const [token,n] of expected)if((actual.get(token)??0)<n)return false;
 const allowed=counts(implicitNumbers.flatMap(([en,kr])=>
  [...ko.matchAll(kr)].slice(0,[...source.matchAll(en)].length).flatMap(m=>m[0].match(numeric)??[])
 ));
 return [...actual].every(([token,n])=>n<=(expected.get(token)??0)+(allowed.get(token)??0));
}
export function translationIssue(source,ko){
 if(typeof ko!=='string'||!ko.trim())return 'INVALID_CANDIDATE';
 if(!samePlaceholders(source,ko))return 'PLACEHOLDER_MISMATCH';
 if(untranslatedForeign(ko).length)return 'UNTRANSLATED_LATIN';
 if(!numbersMatch(source,ko))return 'NUMERIC_MISMATCH';
 const abbreviations=s=>JSON.stringify((s.match(statAbbreviations)??[]).sort());
 if(abbreviations(source)!==abbreviations(ko))return 'ABBREVIATION_MISMATCH';
 if(Object.values(requiredTerms(source)).some(term=>!ko.includes(term)))return 'TERM_MISMATCH';
 return null;
}
