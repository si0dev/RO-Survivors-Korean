import test from 'node:test';
import assert from 'node:assert/strict';
import {loadRecords} from '../tools/records.mjs';
import {placeholders,sha256} from '../src/core.mjs';

// Reviewed terminology records; retain the original source hashes and placeholders.
const reviewed=[
 [
  "48bc8d1837ec1a97c85b8a216eb1959f6c8a3298a13e6930d7d5662982da9f7f",
  "9488815f5c42911eb1e153f824bfcf7add67dd74859520ed3e9758572a67fd01",
  [],
  "동빙 시간 +0.3초."
 ],
 [
  "fd45d26c85bc358878a426013682afe4bb2b0c61856f9a60081d76e7eccdef4e",
  "be1989efec3a9c345ee1eb2fe4c8fa4807a67af564521bbc38a90da322ffd4a6",
  [],
  "불꽃 +1개, 피해량 +15%, 지속시간 증가 및 캐스팅 시간 감소."
 ],
 [
  "47ff449c04cfcd1286f739ca8fd75b9fdaf42827db024f071c3d5c77ce9aa1d5",
  "e20a45566532d05996866ca08f73a397706e71b23c71fc2a14c2ec9e071f985c",
  [],
  "불꽃 +2개, 피해량 +15%, 지속시간 증가 및 캐스팅 시간 감소."
 ],
 [
  "5bb7fa30cc95501e40096268fd4a1bd5e9de12e8d86a5c0b046059d5c84a202c",
  "e7945eb9e29108f23b844e93faabfa94bcbfe4289395a2a312a5d70aac2b42af",
  [],
  "피해량 +20%, 범위 +10%, 캐스팅 시간 증가."
 ],
 [
  "a223d4bcd8745b1355679ed7ee7eece79bf6e09ecd55167a4c2e69c197840515",
  "639db55bb5aeea8bcc5a60fc9151dc93d74ba9c0d60c5d83d1a0f09d1e2a9396",
  [
   "{0}"
  ],
  "캐스팅 속도 +{0}"
 ],
 [
  "c502b4215001dd5fbf051cb2420844483403da6eead3c6ed10395ddc5ccd6e2e",
  "cbbc436d5ab7cb3e027b6ae0b09f1b78a9d22f694e779dd0eaecfae350ed4154",
  [
   "{0}"
  ],
  "썬더 스톰 캐스팅 속도 +{0}."
 ],
 [
  "3a6653d282ab384fcee067bf86b42fa7825ab607de1556b6a6260c9639f45f29",
  "027977f6bc29f44b2f45718a40a43e558cf8a51392607bafd46d6b92a785a2ab",
  [
   "{0}"
  ],
  "동빙 시간 +{0}초"
 ],
 [
  "2b9ddb7b0de963a613a080024461bc35fea78e743eebab9a3695564e9bd04a62",
  "24fc08320d3a3fa12a5f9c9fb77724a79f011feb6d575372abed6ce86544418e",
  [
   "{0}"
  ],
  "피해량 +{0}%, 동빙 시간 증가."
 ],
 [
  "7926dd19a77aeed819d9515fa86e25e273cba8c2bb45e8eb5c7b9826906b745f",
  "09f8f28af165aea736f4647c1dd15823ac93c846e6e10e824d1c81acdce1c786",
  [
   "{0}"
  ],
  "캐스팅 속도 +{0}%"
 ],
 [
  "eccf971ef1eef470c8dab103557d31f445d2c40a563bcf03fe1239dd0c55851a",
  "83a86f4aa25c0b2d46168717cb418201cb999b9c2a4616cc1c0d108498cf105e",
  [
   "{n}"
  ],
  "스테이터스 포인트 +{n}"
 ],
 [
  "1cffe5eb5760866ba7531c863c2120b41eb62ca0b83856549a253a0e50ab2c16",
  "e0f5a67433e05e6aa8b8b42d7e2582472ecd805c15c7438d41380a170fe75356",
  [
   "{v}"
  ],
  "캐스팅 속도 +{v}"
 ],
 [
  "2e40df5b789b78e9aa251e527da62c0929d1657ea780a262fbe9cad4b9657775",
  "38cc061b5aacc664fd51cbf6affd940dcbbeef1b0f7c42f3320ce7dec12b6d6f",
  [
   "{0}"
  ],
  "캐스팅 시간 -{0}%"
 ],
 [
  "8d7119dec2ff0109bb09377d1ebc914235e069fe361c3d1b3bebd4ee70c80054",
  "4a2e1b32313978daff791f6e572f23a7817b3736239a7be162c8a8805555f219",
  [
   "{0}"
  ],
  "캐스팅 시간 -{0}%."
 ],
 [
  "ba5fa151642990d18b30ff0bba7b73aa5f99724252f885907d0490d6aef13876",
  "4b63b96ae5c589ab93aa1024699b1137f822d73f3f4d6cd2749bbf4fa9193440",
  [],
  "스턴"
 ],
 [
  "4eb42dd885a8656ed1129e53c09c92b1a86b762abbbba5968910cbb05e358def",
  "246799a1a21206bfce6b1a2385e2c9ceb62f0fdbf5831a670cfd43cb172929c1",
  [],
  "흑사왕 구슬"
 ],
 [
  "9508dab4f47ec7e55c90cc8ba563cd4a3e0484891957eac4f184f4f4307a2a87",
  "1b2c08a8733d7ff1d06e726107a977124929c975066a3a606d19055dfd4e3dbd",
  [],
  "등급"
 ],
 [
  "4696084ff61edce4464e761c3bad825458fd607d17d5a64b1aed19bfbcaf5bb6",
  "3d05e469fdcd6476f5db4eca9fad333a5b9c934ee5a15294dcfe1018acfaa768",
  [],
  "효과 등급"
 ],
 [
  "186ad917159f2d1f441d66fcf82beb311d808b6ffa5f923601c3d28567450281",
  "920e413c7d411b61ef3e8c63b1cb6ad058d5f95f8b481dbafe60248387d8c355",
  [],
  "스테이터스"
 ],
 [
  "1d269c1b23c1437023bad8b88ddc85c690fd0e1bbe68e9c264e78f0a1615796c",
  "90455f09dfad57fd6f8ea2c398ef120a1b2b54582a2e4fb9900bc7e41e688e91",
  [],
  "캐스팅 시간"
 ],
 [
  "4d579c4056d9a61c578543b746a7736ba1bd514ed876c002146eb9ab26c29d8e",
  "e36ceed7d787b05c0298018d6b12a11ff0de3d88d415adb9cdedbed3ffc11641",
  [
   "{0}"
  ],
  "카아히가 활성화되고 카우페 충전이 남아 있을 때 피해량 +{0}%"
 ],
 [
  "7d2cd8efd68264b228a26e38f93ebb11748114715222382f4c03911d02ab0081",
  "7eab371e6877fb6846db3b739cdd2a03c8f825f605b3bf853ba1415bacc485d2",
  [
   "{0}"
  ],
  "카아히가 활성화되고 카우페 충전이 남아 있을 때 피해량 +{0}%."
 ],
 [
  "72b9ceed90b64be9dcea90732e65081b7db45c11e04da8d5b32e4e53db514904",
  "4203bd4fae640a870795a1c8e6504498e9543dd95ed7d1ef4e3d231c813458fe",
  [
   "{0}"
  ],
  "주변 지면에 {0}초 동안 신성한 원을 만들어 축성합니다. 매초 영역 내 적에게 피해를 주고 표식을 남깁니다. 표식이 붙은 적은 모든 성속성 스킬로부터 더 큰 피해를 받습니다(언데드 및 암속성 적에게 효과적)."
 ],
 [
  "033c35b96415c926aaa33281894d328b5b653d7af07d0909a3b78bf6fe15b304",
  "397648e22a99eb3a170a3faa3df556edb525581c8e107970e6cc77aa1c45180a",
  [
   "{0}"
  ],
  "크레이지 업로어의 충전 횟수 +{0}회."
 ],
 [
  "95f5721ac1a538f049b15ff70272f03b1296bf55c848a5077d39f7ce72f82da7",
  "804a4f67315fa881f3c755321df7f47374ca3e7025c18c0a071f7a3be08b8a59",
  [
   "{0}"
  ],
  "크레이지 업로어의 충전 횟수 +{0}회."
 ],
 [
  "8a993bd20845b29be0d8b95b3587feb15ade60191b484e10295e4555fdca2d27",
  "fdbfc6c30a41959b5033a2ee2c18bf08aff3bda8b9ecc124755939bda2b514f9",
  [],
  "추가로 받는 성속성 피해량"
 ],
 [
  "66bc9bb73a4fe861ce5d0b468085d56cd17030206a94950f65a02e693ce7c9d2",
  "982969cbd039af96ab6de661d936d5e1c2f1c63328028f8fbcf9efb66c49975b",
  [],
  "손재주: 캐스팅 시간 감소(단일 대상은 DEX 100, 범위는 DEX 150에서 즉시 시전). 포인트당 이중 시전 확률 +0.1%, 원거리 직업은 포인트당 ATK +3도 획득합니다."
 ],
 [
  "d3db715bc620b6e639e76bd0f56b9a2769c9bc587a8e81e78563ae1fde1d9901",
  "fe68c446b916ced97b23ebd9d67fc29bdcce492b754797016609d6168d8ab4e9",
  [],
  "캐스팅 비약"
 ],
 [
  "5d97027f738109defae27c7451d0d0777b53f16030f6242a2df84554270cc999",
  "381123ffacc183cbdb0b1c19f092da77be34be4d857d8e805cef6df96caa514a",
  [],
  "전투 스탯"
 ],
 [
  "ccb3c5188137f8110997fe9364a8ff18a05a1b10b52177023eef241dd04834c2",
  "8d4922c1a27662d7b5d458b936bd65c9b421d1195737033b3d145f4942463835",
  [
   "{0}",
   "{1}"
  ],
  "깊은 냉기: 적이 동빙 상태가 아니어도 적중할 때마다 {0}% 확률로 {1}%의 깊은 빙결 피해(두 배 피해)를 가합니다"
 ],
 [
  "00489b72ada5c5262b5be83d3221956901a69965b32d711ae2429bc15e1d3afe",
  "3b08f3500235340e7afdb7c291c48d1393ce1d7d7299d3531ce9242402b3de97",
  [
   "{0}"
  ],
  "주변에 거대한 빛의 십자가를 만들어 강력한 성속성 피해를 가합니다(언데드 및 암속성 적에게 효과적). 현재 HP의 {0}%를 소모합니다."
 ],
 [
  "4771106e2e339770434b83daa66c7f57ffcbfa9d10bfb9387a1f94ff5cd07653",
  "7036c74a016e8af739cd88cdd8274e5ac61e8482f114d00c2b7537a0e05520b6",
  [
   "{0}"
  ],
  "시장의 외침: 충전 횟수가 1회 증가하고 충전을 소모하는 스킬 피해량이 {0}% 증가합니다"
 ],
 [
  "a90c520de19af3f8951937056a1d1904e51304cfc69266e5f525e8c40237f9cd",
  "88eda6ff8c6b49789eb1e8737f2d9ef1805dc6efcde8cdd8bb2ad2c62e66614a",
  [],
  "같은 영역을 여러 차례 공격하는 스킬은 랭크마다 파동이 한 번 증가합니다. 연사, 구체 및 칸도 포함됩니다. 대상 수, 투사체 및 충전 횟수는 늘어나지 않습니다."
 ],
 [
  "d7413ef06d325c75fc91edd672fefa12c4d88f5e61cb7fa2350fd0fe118e39f6",
  "c5b8f4b35cc335a6901f4b023f54fb745b9f5dabaaa83e6c019d7da91072c04c",
  [],
  "등급별 선택:"
 ],
 [
  "1731fdd805b3e5e51227a1d4d7d6bcc81c9175f94511776ef9eed054c9d1af0f",
  "f228a13a59ea08777ec77451e928eb24f5a236c13b9d7efbefd765bd2294b0d2",
  [],
  "전투 레벨"
 ],
 [
  "21eb73a7922be0d77d88e64ff48f4b8044b6150bdd275813992d8207fc8a7e51",
  "29875517593e6079f67e1f0a5375e1b61f3aba68748be2b25b9c0e8b84182091",
  [],
  "최고 전투 레벨"
 ],
 [
  "0838a74d6dc529a2534fcef29be70c9c40059ec2c9cc1c9237fcac69c0117a69",
  "af0a7c4f97a6feca4fbf554c7c637e02dd470656972554ff62882e7d3578abff",
  [
   "{0}"
  ],
  "주변 적을 둔화시키고 소량의 성속성 피해를 주는 파동입니다. 홀리 라이트와 루아흐는 둔화된 적에게 피해량 +{0}%를 얻습니다."
 ],
 [
  "9733e6ea1f7714a06ad484a234cf53231b81d2cc08acf7bf48df783b4e345b64",
  "54819b712b64f703ae652b8fcfa09a74ca24eb97005bdad0ead7d561a984f573",
  [],
  "회전형"
 ],
 [
  "94b27cc76a20efc1054238486b64667eaf91ff5bd01d4a4d4edc46f035776b66",
  "4ef03448586368dcaa68b1ac33e15254709b61e85a6ab4a5b4eb01974c210ebd",
  [],
  "캐스팅 포션"
 ],
 [
  "d9e3177c494ea1ca6e9df15d7561740fcf79b30f6acb94621723f0751e70674a",
  "68741db0effe2a4f82fc0be9ef129a6aa4a79cbf29d23b42b23cfd28b6bc6e21",
  [],
  "캐스팅 속도"
 ],
 [
  "017be1c6fce0f7d0756be52aca995b28bee6dbba79052d4ae5360db79ccfbee5",
  "bb33da98eadb855055b405380228c6a1d691d128ae075e93a57a86c3dcb02e16",
  [],
  "버프 캐스팅 속도"
 ],
 [
  "f7f522dab0ec87d1c4d5cd6a6beae84eaf3bd5570187219650477ec94b7d6093",
  "e1740145916f3ce5476075f70259290bd7d02e670b1947803750d666c647f0be",
  [],
  "받는 피해량 감소"
 ],
 [
  "cc5709878ca9082351ac4e6d7ce9b8d9eda69b86860015d2b3d8123bf8e0ea9d",
  "dc6abeca1dd6cc2faf1cffe1d8be71d7a72f6e499b0104987f79016304a53b1d",
  [],
  "소울 드레인: 소울 스트라이크로 몬스터를 처치할 때마다 충전 횟수가 1회 증가합니다. 다시 시전하면 충전당 대상이 1명 증가합니다(모두 소모)."
 ],
 [
  "1a906c224cbff53dbd0088615b15b0c4e368907e9f655c3cefa398af6307cf5c",
  "ac3346ca4b7995ae4a1a5817657a71ffb1574a44fca667151daeb5ed97c4d47d",
  [
   "{0}"
  ],
  "자신에게 {0}초 동안 축복을 부여합니다. 피해량 및 캐스팅 속도가 증가합니다."
 ],
 [
  "73f1aa700a9d9e5bc7bdb97976bc28b1f12fadd5684c2024277b20515ff73c49",
  "78fdf6fd71589045f16e17ab7ce535334eebc83d72abf4c77a13868fc9e08c39",
  [],
  "애로우 스톰"
 ],
 [
  "163f785c6529e9ec557b06d78f1b29c1203c7291d4d5d5b4eb1fcd3e4dfcbe61",
  "070357a08de0d6c22945eb84173ecabec418ea0e29d0bfbb851002cc2d250ab3",
  [],
  "스테이터스 포인트가 서버에서 검증한 전투 기록의 Base Lv와 일치하지 않습니다."
 ],
 [
  "25be5de6034eab08b3f6bf11d5db0a91b94d3a50e9c01576e0dd3d64be89530c",
  "a8a06e4a5695553c674ef4cf83caa357f4ea25167fe957b3761e7834c94f88cb",
  [],
  "장판"
 ],
 [
  "72bc2e565c121eef0cefa276522c3b2548ce9e3be2c75fd95b836e827e65a00b",
  "7bb83149fb53014f6d3dd0d35c7fe75c2bd71829987518faf8c888e46339b70b",
  [],
  "받는 피해량 감소"
 ],
 [
  "151a2c41895b0abc03f0aea23efd11e45255fce0376bac13538c3256fad035b7",
  "51a4d337532916803a6638a981b7a28851c917e27fce26fbe35b8969ec678c98",
  [
   "{n}"
  ],
  "충전 {n}회 남음"
 ],
 [
  "561664b5c38456431cc6e099739b8e924245b9ee3fd1647c343e24280ff5133e",
  "3c92682caee68df03a0220669307d429f04f3f761ea91573edbbabfc3d367c4b",
  [
   "{n}"
  ],
  "스테이터스 포인트 {n}개"
 ],
 [
  "9818b6ac40c4b82f37d93bd7b522ea3c0b237bcf8013fd22e7d951699ed126be",
  "85422d877c750b6a6e22d3bde5ef3aadca9c57be3ec72dfff3691d8c4815d7d9",
  [
   "{n}"
  ],
  "스테이터스 포인트 {n}개"
 ],
 [
  "5e25e1959a28f31e409d8eda420898267c03e72bfffad3554865b89dfaf27a7b",
  "b11ca33e0da4fde7345c48a058dd916f0b529db745ab317cfa43e3937627d69c",
  [],
  "스탯을 초기화하시겠습니까? 모든 스테이터스 포인트를 돌려받습니다."
 ],
 [
  "fc432bd423770cbfe682751fc99a9aa1ba66806c2005cc2198a61edd57648f23",
  "bf0660ba42cde045c64a4fd21f7a9de6b77b8cf99ff1a6c0c99dc70d42ff779c",
  [],
  "아수라"
 ],
 [
  "29bbda8c578556e5106f887f1ceac5c690d601909d424885d2852d8d82371ee0",
  "a389ecf3bad8cd164e3ddb6d628f55b8f31ae6de00d5f6e68ed1a26ae7f0daa5",
  [],
  "불사속성 스크롤"
 ],
 [
  "2199501daac069eee92243e3c65c09419e6715f913d143db9c51fbba1badc37a",
  "5e8c8418341be999457acdb5886d5dae381c7393dc5006fbfc7160aad7716f63",
  [],
  "콜드 볼트의 신격(깊은 냉기): 적중할 때마다 20% 확률(랭크당 +10%)로 적이 동빙 상태가 아니어도 100% 위력의 깊은 빙결 효과가 발동하여 두 배의 피해를 줍니다. 기존 축적된 서리 효과를 대체합니다."
 ],
 [
  "cb7ab7cb46abdf0093b74071a26a1d8190290aa988d64648631e18df0cf40de2",
  "202af9d326d9f50d8cfa8aa2540e540d063b2e766b6c4358be5c72598eb76df2",
  [],
  "개편된 유물(등급에 따라 옵션 1회 부여 기준): 기억(무닌) — DEX 3~5, 관통 확률 1~3%(관통 확률 상한 75%에 도달해도 DEX는 계속 증가); 사고(후긴) — INT 3~5, 캐스팅 속도 3~5; 힘(메긴기오르드) — STR 3~5, 이중 시전 확률 3~5%; 수호(발키리의 갑옷) — 방어력 1, 최대 HP 5~10%; 생명(오딘의 축복) — 5초마다 HP 2~6 회복, 최대 HP 5~10%."
 ],
 [
  "bd823c7ca6a6babc439cee1452bac4708ee0eec25917481131e234f17776bfd9",
  "1c9a119cec991840e1c615284f16c4f9939391bd3769c04c4f1f1a8f94763315",
  [],
  "콜드 볼트: 둔화 및 동빙 확률 강화가 더 이상 등장하지 않습니다. 항상 1.7초 동안 둔화를 부여하며, 동빙은 동빙 특성이 있을 때만 발생합니다."
 ],
 [
  "03834614db35530a5d4f04157954841d6f031f74535f40283f8f4a7fab8dc4a0",
  "982969cbd039af96ab6de661d936d5e1c2f1c63328028f8fbcf9efb66c49975b",
  [],
  "손재주: 캐스팅 시간 감소(단일 대상은 DEX 100, 범위는 DEX 150에서 즉시 시전). 포인트당 이중 시전 확률 +0.1%, 원거리 직업은 포인트당 ATK +3도 획득합니다."
 ],
 [
  "221c540406a962d6029bcd2e85b5ce834261d79af72e65628278a0f9ee3714a3",
  "d761483404f7ad1131b6dd789f479534359da4a520734eb2e921715579487042",
  [],
  "스테이터스 포인트 · 필요 레벨:"
 ],
 [
  "7aac0a30f5175448a091d85ab5d3e6c1fd9df00203b5d9097a5f0177a6917f4c",
  "922af3acc607613c3546d5e5ba2f857567ec727fd028cdd06e72755fbb461d6a",
  [],
  "스테이터스 포인트"
 ],
 [
  "81e39509d485c1d45bae73ff1b3e35e313aa33365f35b2dc93c040dd87a6b191",
  "dc04ec313ecc44a257ca0e2582c9dc40233ee9cbf42d94a81bc83b54899ee984",
  [],
  "보스, 정예, 언데드, 표식·중독·석화된 대상 등"
 ],
 [
  "f5893f320103be4bb5fb2ad2e2509efc1fe0f9225aa994cfe706fd2ae1ce37cb",
  "e1740145916f3ce5476075f70259290bd7d02e670b1947803750d666c647f0be",
  [],
  "받는 피해량 감소"
 ],
 [
  "a4cc207bd46e8749c1e289bf6b76106571dcd94440a0deb4f254933c64d6c277",
  "2b10451a67deea7dcd96e8878e7303c7bd90d8d5b8f77a4b146e1490b9e24960",
  [],
  "최대 HP의 15%(최소 30)를 회복합니다. 몬스터가 1.5% 확률로, 정예는 항상, 보스는 두 배로 드롭합니다. HP가 낮은 상태에서 45초간 고기를 얻지 못하면 다음 처치에서 반드시 드롭합니다."
 ],
 [
  "60da1461a04d0f66acc5afcdb9e93c6fceb09124855cfd9272ae9e5a986f3dd6",
  "4b63b96ae5c589ab93aa1024699b1137f822d73f3f4d6cd2749bbf4fa9193440",
  [],
  "스턴"
 ],
 [
  "1d318f68fae785d959084c1186099e375920b81669458703b80fce9df6dcf268",
  "d750b293d515d0b7728d78050da8ce1d3675e3db9337c14cb7f567f6938a1676",
  [],
  "제자리에서 완전히 얼어붙습니다. 보스는 동빙되지 않습니다. 일부 스킬은 동빙 대상에게 추가 피해를 줍니다."
 ],
 [
  "c66b3b7a1d60f011373552c9d1b8aa825c8f2be95ee71b039bb973ae14ebc1b7",
  "d9620fedd27a3f78c68c7bd7485dd093433c75dd2774624897fb1f6ae2876a05",
  [],
  "스킬은 재사용 대기시간이 끝나고 대상이 있으면 자동 발동합니다. 캐스팅 스킬은 시전 중 대상을 고정하거나 범위 스킬의 지면 원을 표시합니다. 범위 내 정예와 보스가 우선 대상입니다."
 ],
 [
  "086ba47931b63554eca79078ed21aa394a4508a347faee061ef047c2b29ef028",
  "a93d389804ee0490f1903ab26500a66a695ce65fa7ecb074d79771857d074355",
  [],
  "영웅"
 ],
 [
  "c04c40304d3c9b152564e7df5644fa6c39398b76369ee45a960edd98cd81fd77",
  "6da673ae792c12fa9a5cd64c9c46750c703fb55bbd83331d1b601de214c647d7",
  [],
  "강화 수치를 배율로 증가시킵니다. 전설은 영웅 하나와 희귀 하나의 강화가 동시에 적용됩니다. 정수 수치(대상, 투사체)는 +1, 영웅 +2, 전설 +3입니다. 단 상한이 있는 투사체 추가는 일반 카드로 한 번에 1개씩만 등장합니다. 관통 확률은 일반 2%에서 전설 10%까지 증가합니다."
 ],
 [
  "fb7aa392c273e0abf57efe5f9c7c6e7ebde5fda197f91265591388bc33b9e8f8",
  "39d10ad3672182fdbbfae9fd93effb2ed98885a9634cca37e4cdcf3dccfb570a",
  [],
  "45초마다 정예"
 ],
 [
  "1d4d793c8173ab06c8ca716b8a7d927444915ff813b3ee6f90c17f10db01107f",
  "e2c0a7a96fc25bd56947a53b8859a9fdccf89e374467f46e69ed7e0e21ad206b",
  [],
  "맵의 모든 보석과 상자를 끌어옵니다. 일반 몬스터에게서 매우 드물게, 정예에게서 10% 확률로 드롭됩니다."
 ],
 [
  "bc3ac399d9c389f981314ed1f6fc301b5ad6d78b63765f1b48dedfcc9e03a7b4",
  "133098412d4371d68f9bf2162a4f3fbc707868259cc3af5672ba9bfab0f463e9",
  [],
  "정예는 항상 상자를 드롭하며 일반 몬스터는 매우 낮은 확률(0.25%)로 드롭합니다."
 ],
 [
  "6309f4797a7a98ef9554c56a93c3dd65cdb89a14fbfb8fc826ef9ce94fe7a448",
  "4ef03448586368dcaa68b1ac33e15254709b61e85a6ab4a5b4eb01974c210ebd",
  [],
  "캐스팅 포션"
 ],
 [
  "49fe2cea1eb7deb593fe4c176d1402a6bdbc0e22149d9c6c66a335f31050697b",
  "fe68c446b916ced97b23ebd9d67fc29bdcce492b754797016609d6168d8ab4e9",
  [],
  "캐스팅 비약"
 ],
 [
  "c0089ae4f2143802e0652c1c1f0a79b87f0a9f263e613719e14324fd03ce06f2",
  "146fa8ebf69307d37691edc58660f448df81ee63ad5b4dcaa2bb45ba3f2924d5",
  [],
  "실드 월: 모든 방패(대상당 방패 수)를 한꺼번에 자신 주변에 원형으로 균등하게 던지며 특정 대상을 조준하지 않습니다."
 ],
 [
  "f59f9a58b9fad2377a75841b0f7612d4cdbba6dc79dfe134bf0fc35966c55472",
  "6dff4a61acff7c832d3701ca050fab8ba480a74ae5f73b7253b4c7a00a584a47",
  [],
  "최대 99. STR, AGI, VIT, INT, DEX, LUK에 분배할 스테이터스 포인트를 얻습니다. RO처럼 필요 경험치가 지수적으로 증가합니다."
 ],
 [
  "2bde53b7c5a386ad35b2da844de27db4837c085b8d876bbf8a71936eed9b5183",
  "03d9efdf7e837e67b6766d4445c0a7d9c792e71c48a0b0a942a956befed4aa6f",
  [],
  "바이아란 섬"
 ],
 [
  "d4e6abae625aec99ddf3f435cafbc12955290879d1c0e2bb54c941a36ba7ce3a",
  "797b5a5988dcade40f3f9726b0039a7ef8be68429bde6718ff77a7e413ae22e3",
  [],
  "몬스터에게서 RO의 드롭 장비를 획득하며 모든 캐릭터가 계정 내에서 공유합니다. 사망해도 이미 가진 장비를 잃지 않습니다. 전투 중 몬스터가 드롭한 장비는 등급에 따른 빛과 함께, 카드는 그대로 바닥에 떨어집니다. 가까워지면 비교적 먼 거리에서도 전투를 멈추지 않고 캐릭터에게 이동하며 아이템 이름이 표시됩니다. 줍지 않아도 이미 소유한 것입니다. 전투 종료 시 정산되지 않으면(게임 종료 또는 연결 끊김) 재접속할 때 전리품이 계정에 들어옵니다. 파티에서는 각자 자신의 드롭을 확인하고 획득하며 마지막에 함께 분배합니다. 일반 몬스터와 정예는 최저 난이도에서 전투당 최대 4개, 최고 난이도에서 최대 8개를 드롭하며 각 보스는 이와 별도로 최대 1개를 드롭합니다."
 ],
 [
  "734295e5f8944f8eeab5d2a2514efb4ab2f8005890428cfccb8af1a0688c0600",
  "902327ca29e463045997330eb6980edfa111a81b340d80a110ad5d270f9743a1",
  [],
  "영웅 등급의 모든 옵션과 스킬 피해량 +10~20%. 티어 2까지는 해당 장비를 사용할 수 있는 1차 직업 스킬, 티어 3부터는 해당 2차 직업 스킬에 적용됩니다. 4개 중 1개는 대신 티어당 기본 공격 피해량 +5%가 부여됩니다(티어 1: +5%, 티어 2: +10%...)."
 ],
 [
  "480aa2d900ee5c1d8aac4befc688d3b648b16b6662f6a19bddb2f76888cdab89",
  "246799a1a21206bfce6b1a2385e2c9ceb62f0fdbf5831a670cfd43cb172929c1",
  [],
  "흑사왕 구슬"
 ],
 [
  "11a3f8f4cb9827adeceb446bba6348c9f44aa27edc37253e5d6d07a4498171ff",
  "c6af6c693a9dee55db462739b3913fb64523794ecfaace96df952520c495750d",
  [],
  "보스 및 정예 대상 피해량 +15% · 피해량 +5%"
 ],
 [
  "e3a3c71a1a439fba8029adb6316557b3dd29125badf3340f82a8cb0bae72f4b8",
  "ccf68fae8e2437a22d084b2aa1db705870430e1af70174549ac5450fc9307e53",
  [],
  "보스 및 정예 대상 피해량 +8%"
 ],
 [
  "e7e0fbcd7f027c3cd1aa51329c02fab5561d7bc2a947ca4d09322f9cb06095fd",
  "3d062aa9ffc35035ec726bf5a4a9df3d0c62da8e18cf7013e3cb59150b080583",
  [],
  "바이아란 섬 MVP"
 ],
 [
  "08312d6889d735f3ddcdbfca53f802c4f8572ad129d6b3d408f1f2b8f24de173",
  "9194ccf56b9cace0ed9d86c9d398ee10ce5cf940f269eaabd0f230967aa24c57",
  [],
  "업적"
 ],
 [
  "36e7ca929cc2c22ed153ddb5452845aec0b4ef33e5dc86abc520bbe98ab5a786",
  "249ede503ebbaa9707224d7a170463b5104de9cb70037b79f32463e313721ee4",
  [],
  "장비, 카드 및 카프라 포인트를 거래하며 전용 채팅을 사용합니다. 양쪽 모두 승인하고 확인해야 합니다. 두 계정 모두 생성 후 3일 이상이어야 하며 하루 5회 거래할 수 있습니다. 공정 거래에서는 모든 아이템을 상인 매입가의 1.7배(장착 카드 가치 포함), 카프라 포인트는 개당 1로 평가합니다. 양측 가치 차이가 최대 10% 이내일 때만 성사됩니다. 새 규칙 이후 전투에서 얻은 미착용 장비를 거래할 수 있으며 착용하면 계정 귀속됩니다. 전설도 동일한 균형 규칙을 적용합니다. 친밀도는 친구와 하루에 한 번 파티로 스테이지 MVP를 처치하면 1포인트 증가하며 최대 30입니다. 3일간 함께 처치하지 않으면 매일 1 감소하고 친구 삭제 시 사라집니다. 친구 간 균형 제한 해제 조건: 일반 장비 2, 고급 4, 희귀 8, 일반 몬스터 카드 12, 영웅 장비 15, 미니 보스 카드 18, 전설 장비 25, MVP 카드 30포인트. 카프라 포인트는 항상 계산에 포함됩니다. 거래로 받은 아이템은 다시 거래할 수 없고 광석도 거래할 수 없습니다."
 ],
 [
  "38188b75840a125c3dc7c6e0ca3ac0e8d6ba44060b6ea140e8786a372d2ec405",
  "1cfb4686474806352fb8e3e7dc9f1c3801f0ed111d390b464f9eb5e55f73e7c4",
  [],
  "2차 직업 캐릭터 전용입니다. 각 층은 1분 동안 진행되며 몬스터가 끊임없이 등장하고 점점 강해집니다. 제한 시간 내 최소 점수에 도달하고 보스가 있으면 처치해야 하며 실패하면 전투가 종료됩니다. 10, 20, 30…층은 2분간 해당 구간 MVP만 등장해 15초마다 몬스터 30마리를 소환하며, 제한 시간 내에 MVP를 처치해야 합니다. 시작 시 보유 스킬의 신격 하나를 선택하며 10층마다 랭크가 오릅니다. 매 층 전 기본 공격과 각 보유 스킬에 해당하는 일반 강화 카드 중 하나를 선택합니다(레벨 업처럼 피해량 +3%, HP +0.5%). 각 구간 5층과 10층 이후에는 영웅 카드가 등장합니다. 50층 클리어 시 모든 캐릭터의 블러드 새비지 염색이 해금됩니다(스타일리스트에서 적용). 전투는 한 번만 저장 및 재개할 수 있으며 현재 층 시작부터 재개합니다. 타워 전용 포인트로 수호자에게 강화와 스킬을 구입할 수 있습니다. 등록 계정이 필요하며 서버가 월간 순위를 위해 각 전투를 검증합니다."
 ],
 [
  "05325f7294db34a1ec02927561ef0c041c59035ccbf2a95105ff41047d1b02bc",
  "82448da0af382ea4dfe6d1d49f728ca24e157c8fd2503ee5c49074d729b60f8b",
  [],
  "주위에 얼음을 폭발시켜 주변 적에게 피해를 주고 2초 동안 동빙시킵니다."
 ],
 [
  "1be86dab2ddd90580c8cfb0d0b9aa95630b93a08bd1e928879c1a47d50e7867a",
  "76c1553ccb932fc14d6d889b2f43998e0f42ad9fc6c4e61471ce2e0bc28308ce",
  [],
  "범위 내 가장 강한 적에게 강력한 화살 두 발을 발사합니다. 보스와 정예에게 50% 추가 피해를 줍니다."
 ],
 [
  "60669d5766a7879341be699d35bfbe6eb2278a93f51bf4728d046c407084963e",
  "b0266feb5ad14db481d0b5ba3893770493e6d453c6d39c8444b4b5ece38371ee",
  [],
  "14초 동안 피해량이 12% 증가하며 보스와 정예에게는 20% 추가 피해를 줍니다."
 ],
 [
  "1e309817c1d3fe0af882f90ad85b172c9c0339a5d9421acbd0ffe113915f1bd0",
  "514538a7ea7d7ccb8d7a2b6879604c1eafc409e35c8276a281d3b9cc703a4133",
  [],
  "깊은 냉기: 적중 시 20% 확률로 적이 동빙되지 않았더라도 100%의 깊은 빙결 효과(두 배 피해)가 발동합니다."
 ],
 [
  "e3c1cd2712e27c93afc291031b7b938b9d7750ffe948b091860ecafb0c7fecdb",
  "dc6abeca1dd6cc2faf1cffe1d8be71d7a72f6e499b0104987f79016304a53b1d",
  [],
  "소울 드레인: 소울 스트라이크로 몬스터를 처치할 때마다 충전 횟수가 1회 증가합니다. 다시 시전하면 충전당 대상이 1명 증가합니다(모두 소모)."
 ],
 [
  "62fa6dd98e33a7b2b83f0fd37e0589780ab643d8467dee13c89aecc654584d50",
  "1c93cf7981e32ea2670da0c5fad4c6c9ea8de7494feef43a68efde846585ba19",
  [],
  "동빙 지속시간 +5초"
 ],
 [
  "769a7ade646e4b0400e63fd8665022349580a0ffcfe54a437cc00f49c9a53a33",
  "83d44e6185376da7da5c97272de4482ca7659980f3da89a841e34eeb1333cb66",
  [],
  "시장의 외침: 충전 횟수가 1회 증가하고 충전을 소모하는 스킬의 피해량이 15% 증가합니다."
 ],
 [
  "852f3cb5da9377164efc4ed8947e0dcfaa2a9a47d04ab1e66866d934d6a11457",
  "d10086a53f8ef7fb3b69885213cc90c92ff8a793ad53b2588ca540d10d00de2a",
  [],
  "11% 확률로 1.5초 동안 동빙"
 ]
];
test('reviewed Korean terminology is present without changing source identity or variables',async()=>{
 const pack=await loadRecords();
 for(const [id,hash,vars,ko] of reviewed){
  const row=pack.entries[id];
  assert.equal(row.sourceHash,hash,id);
  assert.equal(row.ko,ko,id);
  assert.deepEqual(placeholders(row.ko),vars,id);
 }
 for(const [key,ko] of [["Status","스테이터스"],["Cast time","캐스팅 시간"],["Stun","스턴"],["Melee ATK","근거리 공격력"],["Ranged ATK","원거리 공격력"],["MATK","마법 공격력"]]){
  const hash=await sha256(key);
  const matches=Object.values(pack.entries).filter(row=>row.sourceHash===hash);
  assert.ok(matches.length>0,key);
  for(const row of matches)assert.equal(row.ko,ko,key);
 }
});

test('Retired wiki drop labels are absent and retain their approved source hashes',async()=>{
 const pack=await loadRecords();
 const {readFile}=await import('node:fs/promises');
 const catalog=JSON.parse(await readFile(new URL('../translations/catalog.json',import.meta.url),'utf8'));
 for(const [id,hash] of [["f2b17b56ee7aaab42c696926fb1f037d6b7a31f2c2d8c77d684e9747d066aba7","200e17dac172dbffe8f11a35b66702cdb214137e8ee5f36eadef426542e513b4"],["0f276f117daaba375afe75a4aec7528799d3652b562294c8792b81b398a4df12","524395251c57dca7837506cfb7a24a67d48ca19fc7f4c435c68956a8633c334c"],["8f76cc3cf355466a8a70ddd4a6e4e373ce948490f0df8d88ef4eb3f5690435ad","350fade14f5be32f0e442287f0cc11718931f795a5765ea3085269b61267a53b"],["f59118d9adf605e007bb2eaf934403e6c5f6a3d23edcdb6951e40d9bf26a8d86","7824126be81a9327ba0ed6ec8ab33055ee16e829abcb3ae0ad831799d8516976"]]){
  assert.equal(Object.hasOwn(pack.entries,id),false,id);
  assert.equal(catalog.retired[id],hash,id);
 }
});

// Manual Hit/Strike terminology review against the live source hashes.
test('Hit and Strike terminology remains distinct',async()=>{
 const {entries}=await loadRecords();
 assert.equal(entries["50520fa5cb68065eb3d5ca5a83d36fe7bcbfd00b030975ed612997d61121dfcd"].sourceHash,"c8a66c7447c7974af98c5b0db84edb125c70e99224639720d787e85a4129b97d");
 assert.equal(entries["50520fa5cb68065eb3d5ca5a83d36fe7bcbfd00b030975ed612997d61121dfcd"].ko,"공격 적중 시 스턴");
 assert.equal(entries["3dfa241a33d17169a62eea059fb365189a2bb4ff7a4c55e373819b39638acd9d"].sourceHash,"1b7cc2d0717dbb4dc44d509c39291b3799da17afeac18c42f58e69d5f067e402");
 assert.equal(entries["3dfa241a33d17169a62eea059fb365189a2bb4ff7a4c55e373819b39638acd9d"].ko,"원거리 타격");
 assert.equal(entries["3574ae8bcdba57f5405e0a7462dcb479d484b6f2e6ac277ec6d1024836579192"].sourceHash,"dadd5d17c20fcf60cc6a3a297cdac1ef191d58cc2f78cd0928f60c286cb9d1ca");
 assert.equal(entries["3574ae8bcdba57f5405e0a7462dcb479d484b6f2e6ac277ec6d1024836579192"].ko,"최대 단일 피해량");
 assert.equal(entries["4d348906482018b6c2f0c4e396bbd72be616c032baf0c59d6c57a45d5d8b7d3e"].sourceHash,"4e3a3714e64aed23bbfb4b73cf1b395144a77dbeef438ac01c5a06f848a881a6");
 assert.equal(entries["4d348906482018b6c2f0c4e396bbd72be616c032baf0c59d6c57a45d5d8b7d3e"].ko,"정밀 타격");
 assert.equal(entries["cafbe56d6dda948d7b0045615d7d954eaa32b68f265e5f40ee4860b9b5df7e1f"].sourceHash,"c3dfad57c3e7e2d687786eca5e90673ee0b299484f420901d012f09f16bca172");
 assert.equal(entries["cafbe56d6dda948d7b0045615d7d954eaa32b68f265e5f40ee4860b9b5df7e1f"].ko,"적중 1회당 피해량");
 assert.equal(entries["9e5e17990c9a7c2b75fd5d670311122422b7861bce2113f0b3e75f02512ff33a"].sourceHash,"8a043f55ef38458453a5d90a4a8528f6aeef45cbf281fdaf0413fb7cbf9f3058");
 assert.equal(entries["9e5e17990c9a7c2b75fd5d670311122422b7861bce2113f0b3e75f02512ff33a"].ko,"적중");
 assert.equal(entries["a0e780204af88c55c3cdb83ff84a61c1117d820e21e62b938e6b3f0baaaa8e7e"].sourceHash,"f653818a31f33d5ad71ebe3136dc492c04b86763723efa0e54ff9aad64add352");
 assert.equal(entries["a0e780204af88c55c3cdb83ff84a61c1117d820e21e62b938e6b3f0baaaa8e7e"].ko,"부채꼴 타격");
 assert.equal(entries["c8408fa4619c6e15b282e105a9a02ad60ad75b48724d3d99176681a62af1cbe3"].sourceHash,"92c872eb9eff1c86014894c6f5795808a22789c9f128b976fa98c196e66caf7f");
 assert.equal(entries["c8408fa4619c6e15b282e105a9a02ad60ad75b48724d3d99176681a62af1cbe3"].ko,"타격");
 assert.equal(entries["ebd76551a8eb9db96bbdeb866b674f4a9a2a6d49df51109ae253ec87dd808570"].sourceHash,"1b7cc2d0717dbb4dc44d509c39291b3799da17afeac18c42f58e69d5f067e402");
 assert.equal(entries["ebd76551a8eb9db96bbdeb866b674f4a9a2a6d49df51109ae253ec87dd808570"].ko,"원거리 타격");
});
