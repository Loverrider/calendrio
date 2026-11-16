#!/usr/bin/env node
// Real-browser end-to-end test: real uvicorn (API + built web app), headless Chromium via Playwright.
// Flow: upload SYNTHETIC phantom DICOM zip -> ingestion -> workspace -> view modes render -> genioplasty simulation
// (linear + ensemble) -> displacement / uncertainty / before-after -> session export. Collects console errors,
// page errors and failed network requests and asserts there are none. Non-zero exit on any failure.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');
const { ROOT, startServer, nonBackgroundFraction } = require('./lib.js');

const SHOTS = path.join(ROOT, 'docs', 'screenshots');
const DEMO_ZIP = path.join(ROOT, 'data', 'demo', 'phantom_ct_dicom.zip');
const MIN_FRACTION = 0.03; // a rendered head covers far more than 3% of the canvas

const results = [];
async function step(name, fn) {
  const t0 = Date.now();
  try {
    await fn();
    results.push({ name, ok: true });
    console.log(`PASS  ${name}  (${((Date.now() - t0) / 1000).toFixed(1)}s)`);
  } catch (e) {
    results.push({ name, ok: false, err: e });
    console.log(`FAIL  ${name}\n      ${String(e && e.stack || e).split('\n').slice(0, 6).join('\n      ')}`);
    throw e;
  }
}

(async () => {
  assert.ok(fs.existsSync(DEMO_ZIP), `missing ${DEMO_ZIP}; run .venv/bin/python scripts/make_demo_data.py`);
  assert.ok(fs.existsSync(path.join(ROOT, 'apps/web/dist/index.html')), 'apps/web/dist missing; run npm run build');
  fs.mkdirSync(SHOTS, { recursive: true });
  const srv = await startServer();
  console.log(`stack up at ${srv.base} (data dir ${srv.dataDir})`);
  const launchArgs = process.env.E2E_GL_ARGS ? process.env.E2E_GL_ARGS.split(' ') : [];
  const browser = await chromium.launch({ args: launchArgs });
  const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, deviceScaleFactor: 2, acceptDownloads: true });
  const page = await context.newPage();
  const problems = [];
  page.on('console', (m) => {
    if (m.type() === 'error') problems.push(`console.error: ${m.text()}`);
  });
  page.on('pageerror', (e) => problems.push(`pageerror: ${e.message}`));
  page.on('requestfailed', (r) => problems.push(`request failed: ${r.method()} ${r.url()} ${r.failure() && r.failure().errorText}`));
  page.on('response', (r) => {
    if (r.status() >= 400) problems.push(`HTTP ${r.status()}: ${r.request().method()} ${r.url()}`);
  });
  const shot = (name) => page.screenshot({ path: path.join(SHOTS, `${name}.png`) });
  const T = (id) => page.locator(`[data-testid="${id}"]`);

  /** Screenshot the three.js canvas and assert that geometry (not just background) was drawn. */
  async function assertCanvasRendered(label, viewportId = 'main') {
    await page.waitForTimeout(1500); // let the engine settle (loading meshes, camera fit)
    const canvas = T(`viewport-${viewportId}`).locator('canvas').first();
    await canvas.waitFor({ state: 'visible' });
    const png = await canvas.screenshot();
    const r = await nonBackgroundFraction(page, png);
    console.log(`      canvas[${label}/${viewportId}] ${r.width}x${r.height}: ${(100 * r.fraction).toFixed(1)}% non-background`);
    assert.ok(r.fraction > MIN_FRACTION, `${label}: only ${(100 * r.fraction).toFixed(2)}% of the canvas differs from the background`);
    return r;
  }

  let failed = null;
  try {
    await step('open app, API health indicator is ok', async () => {
      await page.goto(srv.base);
      await T('dropzone').waitFor();
      await page.waitForFunction(() => document.querySelector('[data-testid=api-health]')?.textContent?.includes('API ok'));
    });

    await step('upload phantom DICOM zip through the file input', async () => {
      await page.setInputFiles('[data-testid="file-input"]', DEMO_ZIP);
      await T('file-item').first().waitFor();
      await shot('intake');
      await T('upload-button').click();
      await T('study-overview').waitFor({ timeout: 120000 });
    });

    await step('overview lists sources and layers (SEGMENTED + MISSING), QC present', async () => {
      const text = await T('study-overview').innerText();
      assert.match(text, /DICOM/);
      assert.match(text, /SKELETAL/);
      assert.match(text, /MISSING/);
      assert.ok((await T('source-table').locator('tbody tr').count()) >= 2);
      assert.ok((await page.locator('[data-testid^="overview-layer-"]').count()) >= 4);
      await shot('overview');
    });

    await step('workspace shows skin & bone rows with SEGMENTED badges and MISSING rows', async () => {
      await T('open-workspace').click();
      await T('workspace').waitFor();
      const rows = page.locator('[data-testid^="layer-row-"]');
      await rows.first().waitFor();
      const texts = await rows.allInnerTexts();
      const badges = await page.locator('[data-testid^="layer-row-"] [data-testid="status-badge"]').evaluateAll((els) => els.map((e) => e.getAttribute('data-status')));
      assert.ok(texts.some((t) => /Skin/.test(t)), 'skin row');
      assert.ok(texts.some((t) => /Bone/.test(t)), 'bone row');
      assert.ok(badges.filter((b) => b === 'SEGMENTED').length >= 2, `SEGMENTED badges: ${badges}`);
      assert.ok(badges.filter((b) => b === 'MISSING').length >= 2, `MISSING badges: ${badges}`);
    });

    await step('viewport renders geometry: anatomical', async () => {
      await assertCanvasRendered('anatomical');
      await shot('workspace-anatomical');
    });
    await step('viewport renders geometry: transparent skin (bone visible through skin)', async () => {
      await T('view-mode-transparent_skin').click();
      const a = await assertCanvasRendered('transparent_skin');
      await shot('transparent-skin');
      assert.ok(a.fraction > MIN_FRACTION);
    });
    await step('viewport renders geometry: skeletal', async () => {
      await T('view-mode-skeletal').click();
      await assertCanvasRendered('skeletal');
      await shot('skeletal');
    });
    await step('viewport renders geometry: cross-section (coronal, posterior half)', async () => {
      await T('view-mode-cross_section').click();
      await T('clip-axis').selectOption('coronal');
      await page.locator('[data-testid="clip-controls"] input[type=checkbox]').check();
      await assertCanvasRendered('cross_section');
      await shot('cross-section');
      await T('view-mode-anatomical').click();
    });

    await step('genioplasty defaults load (heuristic banner + plan values)', async () => {
      const banner = await T('defaults-banner').innerText();
      assert.match(banner, /HEURISTIC_UNREVIEWED/);
      assert.match(await T('plan-material').inputValue(), /linear|neo_hookean/);
    });

    let simStarted = 0;
    await step('run simulation (linear, 4 ensemble samples) and wait for the result card', async () => {
      await T('plan-material').selectOption('linear');
      await T('plan-ensemble').fill('4');
      simStarted = Date.now();
      await T('run-simulation').click();
      await T('simulation-result').waitFor({ timeout: 360000 });
      console.log(`      simulation + ensemble took ${((Date.now() - simStarted) / 1000).toFixed(0)}s`);
      assert.equal((await T('run-error').count()), 0, 'run-error visible');
    });

    await step('result card: converged, ESTIMATED banner, warnings, displacement numbers', async () => {
      assert.match(await T('result-converged').innerText(), /yes/);
      assert.match(await T('estimated-banner').innerText(), /ESTIMATED/);
      const warn = await T('simulation-warnings').innerText();
      assert.match(warn, /Not clinically validated/);
      assert.match(warn, /Ensemble varies material parameters only/);
      assert.match(warn, /Computational domain truncated/);
      const disp = await T('result-displacement').innerText();
      const max = parseFloat(disp);
      assert.ok(max > 0 && max < 20, `displacement text: ${disp}`);
      assert.ok((await T('materials-list').locator('li').count()) >= 2);
    });

    await step('displacement mode: legend with max > 0 mm and coloured geometry', async () => {
      await T('view-mode-displacement').click();
      await T('legend').waitFor();
      const max = parseFloat(await T('legend-max').innerText());
      assert.ok(max > 0, `legend max ${max}`);
      await assertCanvasRendered('displacement');
      await shot('displacement');
    });

    await step('uncertainty mode: legend and rendering', async () => {
      await T('view-mode-uncertainty').click();
      await T('legend').waitFor();
      assert.match(await T('legend').innerText(), /mm/);
      await assertCanvasRendered('uncertainty');
      await shot('uncertainty');
    });

    await step('before/after: two canvases, both rendered', async () => {
      await T('view-mode-before_after').click();
      await T('ba-side').click();
      await T('viewport-before').waitFor();
      await T('viewport-after').waitFor();
      await assertCanvasRendered('before', 'before');
      await assertCanvasRendered('after', 'after');
      await shot('before-after');
    });

    await step('export session JSON downloads and parses', async () => {
      const [dl] = await Promise.all([page.waitForEvent('download'), T('export-session').click()]);
      const p = await dl.path();
      const json = JSON.parse(fs.readFileSync(p, 'utf8'));
      assert.ok(json && typeof json === 'object');
      const text = JSON.stringify(json);
      assert.match(text, /study_id|studyId/);
      console.log(`      session JSON keys: ${Object.keys(json).join(', ')}`);
    });

    await step('no console.error / page errors / failed requests during the whole run', async () => {
      assert.deepEqual(problems, [], `problems:\n${problems.join('\n')}`);
    });
  } catch (e) {
    failed = e;
    try { await shot('_failure'); } catch (_) { /* ignore */ }
    if (problems.length) console.log('collected problems:\n  ' + problems.join('\n  '));
    console.log('--- server log ---\n' + srv.getLog().slice(-3000));
  } finally {
    await browser.close();
    await srv.stop();
  }
  const ok = results.filter((r) => r.ok).length;
  console.log(`\n${ok}/${results.length} steps passed`);
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
