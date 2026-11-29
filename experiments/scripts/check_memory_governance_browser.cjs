/* Run headless QA against a running same-origin server. No credentials used. */
const puppeteer = require('puppeteer');
const fs = require('node:fs');
const path = require('node:path');

(async () => {
  const base = process.argv[2] || 'http://127.0.0.1:18088';
  const output = process.argv[3];
  const executablePath = process.env.MEMORY_BROWSER_EXECUTABLE || [
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files/Google/Chrome/Application/chrome.exe'
  ].find(candidate => fs.existsSync(candidate));
  const browser = await puppeteer.launch({headless: true, executablePath, args: ['--no-sandbox']});
  const result = {mode: 'offline_fixture', checks: [], errors: []};
  try {
    const page = await browser.newPage();
    const apiRequests = [];
    page.on('pageerror', error => result.errors.push(error.message));
    page.on('request', request => {if (new URL(request.url()).pathname.startsWith('/api/')) apiRequests.push(request.url());});
    for (const [width, height] of [[1440, 1000], [390, 844]]) {
      await page.setViewport({width, height});
      await page.goto(base + '/web/memory_governance.html?mode=fixture', {waitUntil: 'networkidle0'});
      await page.click('#analyze');
      await page.waitForFunction(() => document.getElementById('ingest').textContent.includes('offline_fixture'));
      await page.click('#retrieve');
      await page.click('#delete');
      const state = await page.evaluate(() => ({mode: document.getElementById('mode').textContent,
        overflow: document.documentElement.scrollWidth > window.innerWidth,
        deletion: document.getElementById('deletion').textContent, storageKeys: Object.keys(localStorage).concat(Object.keys(sessionStorage))}));
      if (state.mode !== 'offline_fixture' || state.overflow || !state.deletion.includes('not_run') || state.storageKeys.length) throw new Error('Fixture layout/state/storage contract failed at ' + width);
      result.checks.push({viewport: [width, height], horizontal_overflow: false, fixture_deletion: 'not_run'});
      if (output) {fs.mkdirSync(output, {recursive: true}); await page.screenshot({path: path.join(output, 'governance-' + width + '.png'), fullPage: true});}
    }
    result.api_request_count = apiRequests.length;
    if (apiRequests.length || result.errors.length) throw new Error('Fixture attempted network/API or had page errors');
    result.passed = true;
  } finally {
    await browser.close();
    if (output) {fs.mkdirSync(output, {recursive: true}); fs.writeFileSync(path.join(output, 'browser.json'), JSON.stringify(result, null, 2));}
  }
  process.stdout.write(JSON.stringify(result) + '\n');
})().catch(error => {process.stderr.write(error.message + '\n'); process.exitCode = 1;});
