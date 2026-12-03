const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const puppeteer = require('puppeteer');

(async()=>{
  const browser = await puppeteer.launch({
    headless:'shell',
    args: process.env.OBS_TEST_LOCAL_NO_SANDBOX === '1' ? ['--no-sandbox'] : [],
  });
  try {
    const page = await browser.newPage();
    const external = []; const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.setRequestInterception(true);
    page.on('request', r => {
      if(r.url().startsWith('file:')) return r.continue();
      external.push(r.url());
      return r.abort();
    });
    await page.evaluateOnNewDocument(() => {
      window.testTime = Date.UTC(2026,11,3,19);
      Date.now = () => window.testTime;
    });
    const load = (f,query={}) => page.goto(pathToFileURL(path.resolve('assets/scenes',f+'.html')).href+'?'+new URLSearchParams(query));
    for(const [width,height] of [[1920,1080],[1280,720],[896,504]]) {
      await page.setViewport({width,height});
      await load('just-chatting');
      const camera = await page.$eval('.video-area', el=>el.getBoundingClientRect().height);
      assert.ok(camera >= height * .18, `camera collapsed at ${width}×${height}`);
      await load('intermission');
      assert.ok(await page.$eval('.layout', el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.top>=0&&r.right<=innerWidth&&r.bottom<=innerHeight}));
      await load('countdown-timer',{timer:'5'});
      assert.equal(await page.$eval('#seconds', el=>el.textContent),'05');
      assert.ok(await page.$eval('.timer', el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth}));
      assert.doesNotMatch(await page.$eval('#note', el=>el.textContent),/timer=/);
      await page.evaluate(()=>{window.testTime+=6000;document.dispatchEvent(new Event('visibilitychange'));});
      assert.equal(await page.$eval('#seconds', el=>el.textContent),'00');
    }
    const location = pathToFileURL(path.resolve('assets/themes/newsroom/overlays/live-location-bug.html'));
    await page.goto(location.href+'?location=Studio+West');
    assert.equal(await page.$eval('#location', el=>el.textContent),'Studio West');
    assert.deepEqual(external,[]);
    assert.deepEqual(errors,[]);
    console.log('Core camera, intermission, and countdown layouts passed at three sizes, offline.');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
