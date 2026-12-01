// Keep production diagnostics free of page text, selectors, URLs and error stacks.
export function wikiFailureCode(error){
 const message=String(error?.message??'');
 if(error?.name==='TimeoutError')return 'TIMEOUT';
 if(/\b(?:ERR_CONNECTION_RESET|ERR_CONNECTION_CLOSED|ERR_CONNECTION_TIMED_OUT|ERR_TIMED_OUT|ERR_NETWORK_CHANGED|ERR_INTERNET_DISCONNECTED|ERR_NAME_NOT_RESOLVED)\b/.test(message)||error?.code==='ECONNRESET'||error?.code==='ETIMEDOUT')return 'NETWORK';
 if(/^(Incomplete wiki coverage|Incomplete or ambiguous wiki navigation)$/.test(message))return 'COVERAGE';
 if(/^(Missing or ambiguous category:|Ambiguous wiki tab:|Duplicate wiki view|Unexpected wiki tab nesting|Detached wiki node)/.test(message))return 'STRUCTURE';
 if(message==='Game updated during wiki verification')return 'BUILD_CHANGED';
 if(message==='Wiki application verification failed')return 'TRANSLATION_MISMATCH';
 if(message==='Build missing'||message==='Main bundle missing')return 'BUILD_MISSING';
 if(message==='Unrecognized startup dialog; not dismissed')return 'STARTUP_DIALOG';
 return 'UNKNOWN';
}
const stages=new Set(['page-open','wiki-entry','navigation','build','category','collect','tab','coverage']);
const transient=new Set(['TIMEOUT','NETWORK']);

// Restart an interrupted scan from a fresh page; never reuse its partial inventory.
export async function retryWikiScan(language,scan,{log=console.log}={}){
 if(language!=='en'&&language!=='ko')throw Error('Invalid scan language');
 for(let attempt=1;attempt<=2;attempt++){
  let progress={stage:'page-open',category:0,depth:0};
  const mark=(stage,category=0,depth=0)=>{
   if(!stages.has(stage)||!Number.isSafeInteger(category)||category<0||!Number.isSafeInteger(depth)||depth<0)throw Error('Invalid scan progress');
   progress={stage,category,depth};
  };
  try{return await scan(mark);}
  catch(error){
   const code=wikiFailureCode(error),retry=attempt===1&&transient.has(code);
   log('WIKI_SCAN_FAILURE '+JSON.stringify({language,attempt,...progress,code,retry}));
   if(!retry)throw error;
  }
 }
}
