// Ephemeral search index for Kaggle: only live source/approved hash matches.
// Never persist this index to the repository or add unapproved model candidates.
import {untranslatedForeign} from '../translation-quality.mjs';
const tokens=s=>new Set(s.toLowerCase().match(/[a-z0-9]+/g)??[]);
const locked={
 'Signature':'대표 스킬','Discovery':'아이템 희귀도','Sword Dance':'소드 댄스',
 'Poison Bomb':'포이즌 밤','Shadow Step':'쉐도우 스텝','Zeny Rain':'제니 레인',
 'Demoralizing Shout':'사기 저하의 함성','Retreat':'리트리트'
};
export function approvedSearch(rows,entries){
 const index=[];
 for(const row of rows){
  const approved=entries[row.id],source=row.en??row.key;
  if(!approved||approved.sourceHash!==row.sourceHash||typeof approved.ko!=='string'||!approved.ko.trim()||untranslatedForeign(approved.ko).length||typeof source!=='string'||source.length>500||approved.ko.length>500)continue;
  index.push({source,ko:approved.ko,kind:row.kind,tokens:tokens(source)});
 }
 function search(source,kind){
  const query=tokens(source);
  return index.filter(r=>r.source!==source).map(r=>{
   let overlap=0;for(const t of r.tokens)if(query.has(t))overlap++;
   const score=overlap?overlap/(query.size+r.tokens.size-overlap)+(r.kind===kind?0.15:0):0;
   return {r,score};
  }).filter(x=>x.score>=0.3).sort((a,b)=>b.score-a.score).filter((x,i,a)=>a.findIndex(y=>y.r.source===x.r.source&&y.r.ko===x.r.ko)===i).slice(0,3).map(({r})=>({source:r.source,ko:r.ko})).filter(r=>r.source.length+r.ko.length<=420);
 }
 function terms(source,hints={}){
  const result={...hints};
  for(const [en,ko] of Object.entries(locked)){
   const match=new RegExp('(?<![A-Za-z0-9_])'+en+'(?![A-Za-z0-9_])','i').exec(source);
   if(match){
    for(const key of Object.keys(result))if(key.toLowerCase()===en.toLowerCase())delete result[key];
    // Discovery is a stat; a longer existing phrase is not the same term.
    if(en==='Discovery'&&/\bOre Discovery\b/i.test(source)&&!/\bDiscovery\b/i.test(source.replace(/\bOre Discovery\b/gi,'')))continue;
    result[match[0]]=ko;
   }
  }
  return result;
 }
 return {search,terms};
}
