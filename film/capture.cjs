// Record the console in fixed time steps, independently of WebGL rendering speed.
const { chromium } = require('playwright-core');
const fs = require('node:fs');

async function capture(url) {
  const browser = await chromium.connectOverCDP(process.env.CDP_URL);
  const context = await browser.newContext({ viewport: { width: 1920, height: 1080 } });
  try {
    const page = await context.newPage();
    await page.clock.install();
    await page.goto(url, { waitUntil: 'load' });
    await page.locator('#btn-plan:enabled').waitFor();
    await page.waitForTimeout(4000);
    await page.clock.pauseAt(new Date(await page.evaluate(() => Date.now() + 1000)));
    fs.mkdirSync('console', { recursive: true });
    const record = async (name, frames, step) => {
      for (let i = 0; i < frames; ++i) {
        await page.clock.runFor(step);
        await page.screenshot({ path: `console/${name}-${i}.jpg`, quality: 96 });
      }
      console.log(name, frames);
    };
    await record('orbit', 108, 96);
    await page.locator('#btn-replay').dispatchEvent('click');
    await record('replay', 108, 54);
    await record('plan', 12, 48);
  } finally {
    await context.close();
    await browser.close();
  }
}
capture(process.argv[2]).catch(error => { console.error(error); process.exitCode = 1; });
