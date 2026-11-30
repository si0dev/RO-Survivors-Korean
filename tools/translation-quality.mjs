// A conservative, explicit allowlist for intentional Latin text in Korean records.
// Do not silently approve unknown English words, even inside otherwise Korean sentences.
const tokens=new Set('ATK MATK HP SP STR AGI VIT INT DEX LUK MVP NPC PvP PVP AoE DPS EXP DEF MDEF ASPD FLEE HIT GS UI ID Lv RO VIP BGM FPS PC MP HUD URL OK MAX MIN CD AFK SFX RGB UTC WASD QWERTY ESC Esc Shift Ctrl Alt Enter Tab Space px RWC KP RMT VPN LB RB LT RT Start II III IV VI VII VIII IX XI XII'.split(' '));
const literals=[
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
