/* Loads the local OBS source as a browser page; native OBS is qualified separately. */
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const puppeteer = require('puppeteer');

const source = pathToFileURL(path.resolve(__dirname, '../assets/scenes/starting-soon.html'));
(async () => {
  const browser = await puppeteer.launch({
    headless: 'shell',
    ...(process.env.PUPPETEER_EXECUTABLE_PATH ? {executablePath: process.env.PUPPETEER_EXECUTABLE_PATH} : {}),
    args: process.env.OBS_TEST_LOCAL_NO_SANDBOX === '1' ? ['--no-sandbox'] : [],
  });
  try {
    const page = await browser.newPage();
    const failures = [];
    const external = [];
    page.on('pageerror', error => failures.push(error.message));
    await page.setRequestInterception(true);
    page.on('request', request => {
      if (request.url().startsWith('file:')) return request.continue();
      external.push(request.url());
      return request.abort();
    });
    await page.evaluateOnNewDocument(() => {
      window.testTime = Date.UTC(2026, 11, 3, 18, 0, 0);
      Date.now = () => window.testTime;
    });
    const load = async query => {
      await page.goto(source.href + '?' + new URLSearchParams(query), {waitUntil:'load'});
      return page.evaluate(() => ({
        timer: document.getElementById('countdown').textContent,
        cue: document.getElementById('cue').textContent,
        paused: document.body.dataset.paused,
        phase: document.body.dataset.phase,
        title: document.getElementById('title').textContent,
      }));
    };
    for (const [width,height] of [[1920,1080],[1280,720],[1080,1920]]) {
      await page.setViewport({width,height});
      const s = await load({title:'M'.repeat(85), subtitle:'Ready when you are', items:'Warm up|Next', timer:'01:05'});
      assert.equal(s.timer, '01:05');
      assert.equal(s.cue, 'Warm up');
      const bounded = await page.evaluate(() => {
        const frame = document.querySelector('.frame').getBoundingClientRect();
        const main = document.querySelector('main').getBoundingClientRect();
        const title = document.querySelector('h1').getBoundingClientRect();
        const track = document.querySelector('.track').getBoundingClientRect();
        return main.right <= frame.right && title.bottom <= track.top && track.bottom < frame.bottom;
      });
      assert.ok(bounded, 'title and countdown must stay inside the layout');
    }
    assert.equal((await load({timer:'2:99'})).timer,'05:00');
    assert.equal((await load({timer:'12:00',target:'2026-02-30T00:00:00Z'})).timer,'12:00');
    assert.equal((await load({timer:'01:00',target:'2026-12-03T18:00:10Z'})).timer,'00:10');
    await page.evaluate(() => {
      window.dispatchEvent(new CustomEvent('obsSourceVisibleChanged',{detail:{visible:false}}));
      window.testTime += 11000;
    });
    assert.equal(await page.$eval('time', el => el.textContent),'00:10');
    assert.equal(await page.$eval('body', el => el.dataset.paused),'true');
    await page.evaluate(() => window.dispatchEvent(new CustomEvent('obsSourceVisibleChanged',{detail:{visible:true}})));
    assert.equal(await page.$eval('time', el => el.textContent),'00:00');
    assert.equal(await page.$eval('body', el => el.dataset.phase),'ready');
    assert.equal(await page.$eval('#timer-label', el => el.textContent),'Ready to go live');
    assert.equal((await load({timer:'0'})).phase,'ready');
    assert.equal((await load({title:'<b>literal</b>',accent:'red;display:none',motion:'off'})).title,'<b>literal</b>');
    assert.equal(await page.$('h1 b'),null);
    assert.equal(await page.$eval('.orbit', el=>getComputedStyle(el).animationPlayState),'paused');
    await page.emulateMediaFeatures([{name:'prefers-reduced-motion',value:'reduce'}]);
    await load({});
    assert.equal(await page.$eval('.orbit', el=>getComputedStyle(el).animationName),'none');
    assert.deepEqual(external,[]);
    assert.deepEqual(failures,[]);
    console.log('Starting Soon: layout, timer, OBS visibility, resuming, bounded input, and reduced motion passed.');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
