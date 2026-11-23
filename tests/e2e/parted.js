const assert = require('node:assert/strict');
const { mkdir, readFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

const url = new URL(process.env.PARTED_TEST_URL || 'http://127.0.0.1:4173/');
const out = path.resolve(process.env.PARTED_OUTPUT || 'test-results/parted');
const quick = process.env.PARTED_QUICK === '1';
const fullCapture = process.env.PARTED_CAPTURE === '1';

async function main() {
  await mkdir(out, { recursive: true });
  const software = process.env.PARTED_SOFTWARE === '1';
  const browser = await chromium.launch({
    channel: process.env.PARTED_CHROME || 'chrome',
    args: software ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']
      : ['--ignore-gpu-blocklist', '--enable-webgl', '--force-high-performance-gpu'],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, reducedMotion: 'reduce' });
    const errors = [];
    const requests = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => {
      if (message.type() === 'error' && !message.text().startsWith('INFO: Created TensorFlow Lite')) {
        errors.push(message.text());
      }
    });
    await page.route('**/*', route => {
      const destination = new URL(route.request().url());
      if (destination.origin === url.origin || destination.protocol === 'blob:' || destination.protocol === 'data:') {
        return route.continue();
      }
      requests.push(destination.href);
      return route.abort();
    });
    const started = Date.now();
    await page.goto(url.href);
    const stage = page.locator('#vista-3d');
    const download = page.getByRole('button', { name: 'Scarica PNG HD' });
    const ready = async () => {
      await page.waitForFunction(() => {
        const button = [...document.querySelectorAll('.render-controls button')].find(b => b.textContent === 'Scarica PNG HD');
        return button && !button.disabled && document.querySelector('#vista-3d')?.getAttribute('aria-busy') === 'false';
      }, null, { timeout: 60000 }).catch(async error => {
        console.error(await stage.innerText(), errors);
        throw error;
      });
    };
    await ready();
    const gpu = await stage.locator('canvas').evaluate(canvas => {
      const gl = canvas.getContext('webgl2');
      const info = gl.getExtension('WEBGL_debug_renderer_info');
      return { renderer: info && gl.getParameter(info.UNMASKED_RENDERER_WEBGL), samples: gl.getParameter(gl.SAMPLES) };
    });
    console.log('Preview in', Date.now() - started, 'ms', gpu);
    const select = name => page.getByRole('button', { name, exact: true });
    const views = { Fronte: 'front', Destra: 'right', Sinistra: 'left', Retro: 'back' };
    for (const [engine, label] of [['fibres', 'Fibre 3D'], ['legacy', 'Originale']]) {
      await select(label).click();
      await ready();
      for (const [name, angle] of Object.entries(views)) {
        await select(name).click();
        assert.equal(await select(name).getAttribute('aria-pressed'), 'true');
        if (quick) await stage.screenshot({ path: path.join(out, `${engine}-${angle}.png`) });
        if (!quick && (fullCapture || (engine === 'fibres' && angle === 'front'))) {
          const time = Date.now();
          const saving = page.waitForEvent('download', { timeout: 240000 });
          await download.click();
          const png = await saving;
          const file = path.join(out, `${engine}-${angle}.png`);
          await png.saveAs(file);
          const bytes = await readFile(file);
          const width = bytes.readUInt32BE(16), height = bytes.readUInt32BE(20);
          assert.ok(bytes.length > 50000 && height >= 1500 && width === height * .8);
          console.log(engine, angle, width, height, Date.now() - time, 'ms');
          await ready();
        }
      }
    }
    await select('Fibre 3D').click();
    await ready();
    if (!quick) {
      await page.evaluate(() => {
        const controls = document.querySelector('.render-controls');
        return new Promise((resolve, reject) => {
          const timer = setTimeout(() => {
            observer.disconnect();
            reject(new Error('Controllo di annullamento non disponibile.'));
          }, 4000);
          const observer = new MutationObserver(() => {
            const button = controls.querySelector(':scope > button');
            if (button?.textContent !== 'Annulla') return;
            clearTimeout(timer);
            observer.disconnect();
            button.click();
            resolve();
          });
          observer.observe(controls, { subtree: true, childList: true, characterData: true });
          controls.querySelector(':scope > button').click();
        });
      });
      await page.getByText('Rendering annullato.').waitFor();
      await ready();
      await select('Usa foto demo').click();
      await page.locator('.photo-slot.has-photo').last().waitFor();
      const generate = page.getByRole('button', { name: 'Crea il modello 3D' });
      await generate.click();
      await ready();
      assert.equal(await stage.locator('canvas').count(), 1);
      const demo = path.resolve('apps/web/public/parted');
      const side = page.locator('.photo-slot input').nth(1);
      await side.setInputFiles(path.join(demo, 'demo-front.webp'));
      await generate.click();
      await page.getByRole('alert').waitFor();
      assert.match(await page.getByRole('alert').innerText(), /troppo frontale/);
      await side.setInputFiles(path.join(demo, 'demo-right.webp'));
      await generate.click();
      await page.getByText('Il tuo modello', { exact: true }).waitFor();
      await ready();
      await select('Aumenta zoom').click();
      await page.getByRole('button', { name: /4C Ricci/ }).click();
      await ready();
      assert.equal(await stage.locator('.visual-host').getAttribute('data-hair-type'), '4C');
      await page.setViewportSize({ width: 390, height: 844 });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390);
    }
    assert.deepEqual(requests, [], 'external requests');
    assert.deepEqual(errors, [], 'browser errors');
    console.log('Parted E2E OK');
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
