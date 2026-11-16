#!/usr/bin/env node
// Real browser, real protected API: upload two synthetic scans, align, view, export, return to parent.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { chromium } = require('playwright');
const { ROOT, startServer, nonBackgroundFraction } = require('./lib.js');

(async () => {
  const fixtures = fs.mkdtempSync(path.join(os.tmpdir(), 'fdt-register-input-'));
  const py = spawnSync(path.join(ROOT, '.venv/bin/python'), ['-c', [
    'import sys, numpy as np',
    'from pathlib import Path',
    'from fdt_api.glb import write_glb',
    'd = Path(sys.argv[1])',
    'v = np.array([[0,0,0],[20,0,0],[0,30,0],[0,0,15]], float)',
    'f = np.array([[0,2,1],[0,1,3],[0,3,2],[1,2,3]])',
    'write_glb(d / "fixed.glb", v, f)',
    'write_glb(d / "moving.glb", v + [7,-4,3], f)',
  ].join('\n'), fixtures], {cwd: ROOT, encoding: 'utf8'});
  assert.equal(py.status, 0, py.stderr);
  const srv = await startServer({FDT_API_TOKEN: 'synthetic-browser-access'});
  const browser = await chromium.launch({args: process.env.E2E_GL_ARGS ? process.env.E2E_GL_ARGS.split(' ') : []});
  const page = await browser.newPage({viewport: {width: 1600, height: 1000}, acceptDownloads: true});
  const test = (id) => page.getByTestId(id);
  try {
    await page.goto(srv.base);
    await page.locator('.api-access summary').click();
    await test('api-token').fill('synthetic-browser-access');
    await test('api-token-apply').click();
    await test('file-input').setInputFiles([path.join(fixtures, 'fixed.glb'), path.join(fixtures, 'moving.glb')]);
    await test('upload-button').click();
    await test('study-overview').waitFor({timeout: 60000});
    const parent = await page.locator('.page-head code').innerText();
    assert.ok(parent);
    await test('registration-method').selectOption('landmarks');
    await test('registration-landmarks').fill(JSON.stringify({
      fixed: [[0,0,0],[20,0,0],[0,30,0],[0,0,15]],
      moving: [[7,-4,3],[27,-4,3],[7,26,3],[7,-4,18]],
      validation_fixed: [[3,5,7]], validation_moving: [[10,1,10]],
    }));
    await test('registration-run').click();
    await test('registration-result').waitFor({timeout: 60000});
    const child = await page.locator('.page-head code').innerText();
    assert.notEqual(child, parent);
    assert.match(await test('registration-result').innerText(), /ESTIMATED alignment/);
    const tre = /Validation landmark TRE: ([\\d.eE+\\-]+) mm/.exec(await test('registration-result').innerText());
    assert.ok(tre && Number(tre[1]) < 1e-6, 'independent validation TRE must recover the known synthetic motion');
    assert.equal(await test('registration-error').count(), 0);
    await test('open-workspace').click();
    const canvas = test('viewport-main').locator('canvas').first();
    await canvas.waitFor();
    await page.waitForTimeout(1500);
    const pixels = await nonBackgroundFraction(page, await canvas.screenshot());
    assert.ok(pixels.fraction > 0.03, 'registered meshes must actually render');
    fs.mkdirSync(path.join(ROOT, 'docs/screenshots'), {recursive: true});
    await page.screenshot({path: path.join(ROOT, 'docs/screenshots/registered-workspace.png')});
    const [download] = await Promise.all([page.waitForEvent('download'), test('export-session').click()]);
    const session = fs.readFileSync(await download.path(), 'utf8');
    assert.ok(!session.includes('synthetic-browser-access'), 'access token must never be exported');
    await page.getByRole('button', {name: 'Overview', exact: true}).first().click();
    await test('registration-parent').click();
    await page.waitForFunction((expected) => document.querySelector('.page-head code')?.textContent === expected, parent);
    console.log('PASS protected browser upload -> landmark registration -> derived study -> 3D rendering -> token-free export -> parent');
  } finally {
    await browser.close();
    await srv.stop();
    fs.rmSync(fixtures, {recursive: true, force: true});
  }
})().catch((error) => { console.error(error); process.exit(1); });
