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

// Only established Korean skill-name annotations may retain Han characters.
const hanja = /(?:아수라 패황권\(阿修羅覇凰拳\)|축기\(畜氣\)|연환전신장\(連環全身掌\)|맹룡과강\(猛龍誇强\)|탄지신통\(彈指神通\)|진검백파도\(眞劍百破道\)|궁신탄영\(弓身彈影\)|이화접목\(移花接木\)|홍염화\(紅炎華\)|나찰파황격\(羅刹破凰擊\)|침투경\(浸透勁\)|철사장\(鐵沙掌\)|금강불괴\(金剛不壞\)|육합권\(六合拳\))/gu;
export function untranslatedForeign(ko){
 const text=ko.replace(hanja,'').replace(/\{\w+\}/g,'');
 const other=text.match(/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Cyrillic}\p{Script=Greek}]+|[A-Za-z\p{Script=Latin}]*[\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f][A-Za-z\p{Script=Latin}]*/gu)??[];
 return [...new Set([...untranslatedLatin(ko),...other])];
}
