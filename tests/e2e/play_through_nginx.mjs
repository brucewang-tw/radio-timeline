// TK-24：透過 Nginx 驗證點句播放。用法（在 web/ 下，需 playwright）：BASE=http://VM REC_ID=<已轉錄 id> node ../tests/e2e/play_through_nginx.mjs
import { chromium } from "playwright";
const B=process.env.BASE??"http://192.168.100.183", ID=process.env.REC_ID;
const b=await chromium.launch({executablePath:process.env.CHROME??"/usr/bin/google-chrome",args:["--autoplay-policy=no-user-gesture-required"]}); const p=await b.newPage();
const audioReqs=[]; p.on("response",r=>{if(r.url().includes("/audio"))audioReqs.push(r.status())});
await p.goto(B+"/",{waitUntil:"networkidle"});
await p.locator(`[data-testid="recording-${ID}"]`).click();
await p.waitForSelector('[data-testid="segment-1"]');
const texts=await p.locator('[data-testid="transcript-segments"] .seg-text').allInnerTexts();
await p.locator('[data-testid="segment-1"]').click();
await p.waitForTimeout(400);
const t1=await p.evaluate(()=>document.querySelector("audio").currentTime);
await p.waitForTimeout(2500);
const st=await p.evaluate(()=>({t:document.querySelector("audio").currentTime,paused:document.querySelector("audio").paused}));
console.log(JSON.stringify({texts,t1,after:st,audioReqs}));
await p.screenshot({path:"/tmp/rt_e2e_play.png"}); await b.close();
