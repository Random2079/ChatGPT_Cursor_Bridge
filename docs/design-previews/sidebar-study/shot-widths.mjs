import {chromium} from 'playwright';
import {dirname,join} from 'path';
import {fileURLToPath} from 'url';

const dir=dirname(fileURLToPath(import.meta.url));
const browser=await chromium.launch();
const page=await browser.newPage({viewport:{width:1300,height:720}});
await page.goto('http://127.0.0.1:8765/astra-hybrid.html',{waitUntil:'networkidle'});
for(const w of [280,338,400]){
  const el=page.locator(`#home-widths .frame.w${w}`);
  await el.screenshot({path:join(dir,`astra-home-${w}.png`)});
  console.log('ok',w);
}
await page.locator('.pages').screenshot({path:join(dir,'astra-inner-pages.png')});
console.log('ok inner');
await browser.close();
