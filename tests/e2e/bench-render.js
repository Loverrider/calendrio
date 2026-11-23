// Accuracy benchmark: renders the reconstructed head at the pose of every photo in a subject manifest.
//   node tests/e2e/bench-render.js --subject <dir> --out <dir> [--engine fibres|legacy|both] [--height 1500]
// Env: PARTED_TEST_URL (default http://127.0.0.1:4173/), PARTED_CHROME (default 'chrome'), PARTED_SOFTWARE=1.
// Yaw: 0 = frontal, positive = camera towards the subject's right side. Pitch: positive = camera above.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');

const constructionRoles = ['front', 'right', 'left'];
// Parted always renders the Middle Part cut, never the subject's current hair (a future mode will write 'current').
const hairState = 'middle_part_cut';

function parseArgs(argv) {
  const args = { engine: 'both', height: 1500 };
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i], value = argv[i + 1];
    if (!key.startsWith('--') || value === undefined) throw new Error(`Argomento non valido: ${key}`);
    args[key.slice(2)] = value;
  }
  for (const name of ['subject', 'out']) if (!args[name]) throw new Error(`Manca --${name}`);
  args.height = Number(args.height);
  assert.ok(Number.isInteger(args.height) && args.height >= 64 && args.height <= 6000, '--height deve essere un intero tra 64 e 6000');
  assert.ok(['fibres', 'legacy', 'both'].includes(args.engine), '--engine deve essere fibres, legacy o both');
  return args;
}

function loadManifest(subject, text) {
  const manifest = JSON.parse(text);
  assert.equal(manifest.schema, 'parted-subject/1', 'schema del manifest non supportato');
  const photos = manifest.photos.map(photo => ({ ...photo, absolute: path.resolve(subject, photo.file) }));
  const construction = {};
  for (const role of constructionRoles) {
    const matches = photos.filter(photo => photo.use === 'construction' && photo.role === role);
    assert.equal(matches.length, 1, `Serve esattamente una foto construction con ruolo ${role}`);
    construction[role] = matches[0];
  }
  const targets = photos.filter(photo => photo.use === 'construction' || photo.use === 'validation');
  const roles = targets.map(photo => photo.role);
  assert.equal(new Set(roles).size, roles.length, 'Ruoli duplicati tra le foto da renderizzare');
  return { manifest, construction, targets };
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const subject = path.resolve(args.subject);
  const out = path.resolve(args.out);
  const { manifest, construction, targets } = loadManifest(subject, await readFile(path.join(subject, 'manifest.json'), 'utf8'));
  const engines = args.engine === 'both' ? ['fibres', 'legacy'] : [args.engine];
  const url = new URL(process.env.PARTED_TEST_URL || 'http://127.0.0.1:4173/');
  url.searchParams.set('bench', '1');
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
      if (message.type() === 'error' && !message.text().startsWith('INFO: Created TensorFlow Lite')) errors.push(message.text());
    });
    await page.route('**/*', route => {
      const destination = new URL(route.request().url());
      if (destination.origin === url.origin || destination.protocol === 'blob:' || destination.protocol === 'data:') return route.continue();
      requests.push(destination.href);
      return route.abort();
    });

    await page.goto(url.href);
    const stage = page.locator('#vista-3d');
    const ready = () => page.waitForFunction(() => {
      const button = [...document.querySelectorAll('.render-controls button')].find(b => b.textContent === 'Scarica PNG HD');
      return button && !button.disabled && document.querySelector('#vista-3d')?.getAttribute('aria-busy') === 'false'
        && window.__partedBench?.ready() === true;
    }, null, { timeout: 120000 }).catch(async error => {
      console.error(await stage.innerText(), errors);
      throw error;
    });
    await ready();
    const gpu = await stage.locator('canvas').evaluate(canvas => {
      const gl = canvas.getContext('webgl2');
      const info = gl.getExtension('WEBGL_debug_renderer_info');
      return { renderer: info && gl.getParameter(info.UNMASKED_RENDERER_WEBGL), samples: gl.getParameter(gl.SAMPLES) };
    });

    // The three construction photos go through the normal file inputs (order: front, right, left).
    const inputs = page.locator('.photo-slot input');
    for (const [index, role] of constructionRoles.entries()) await inputs.nth(index).setInputFiles(construction[role].absolute);
    await page.locator('.photo-slot.has-photo').nth(2).waitFor();
    await page.locator('.cut-option').click();
    await page.getByRole('button', { name: 'Crea il modello 3D' }).click();
    const failure = page.getByRole('alert').waitFor({ timeout: 120000 }).then(() => page.getByRole('alert').innerText(),
      () => new Promise(() => {}));
    const built = page.getByText('Il tuo modello', { exact: true }).waitFor({ timeout: 120000 }).then(() => null);
    built.catch(() => {});
    const problem = await Promise.race([failure, built]);
    if (problem) throw new Error(`Ricostruzione fallita: ${problem}`);
    await ready();
    const info = await page.evaluate(() => window.__partedBench.info());

    const poses = {};
    for (const engine of engines) {
      poses[engine] = [];
      await mkdir(path.join(out, engine), { recursive: true });
    }
    for (const photo of targets) {
      const bytes = await readFile(photo.absolute);
      // Decode in the page (no dependencies); createImageBitmap applies the EXIF orientation like the app does.
      const size = await page.evaluate(async base64 => {
        const binary = atob(base64);
        const data = Uint8Array.from(binary, c => c.charCodeAt(0));
        const bitmap = await createImageBitmap(new Blob([data]));
        const result = { width: bitmap.width, height: bitmap.height };
        bitmap.close();
        return result;
      }, bytes.toString('base64'));
      const isConstruction = photo.use === 'construction' && constructionRoles.includes(photo.role);
      const yawDeg = isConstruction ? info.yawDeg[photo.role] : photo.nominal_yaw_deg ?? 0;
      const pitchDeg = isConstruction ? 0 : photo.nominal_pitch_deg ?? 0;
      assert.ok(Number.isFinite(yawDeg) && Number.isFinite(pitchDeg), `Posa non valida per ${photo.role}`);
      const height = args.height;
      const width = Math.max(1, Math.round(height * size.width / size.height));
      for (const engine of engines) {
        const started = Date.now();
        const result = await page.evaluate(async options => {
          const dataUrl = await window.__partedBench.renderView(options);
          const image = await createImageBitmap(await (await fetch(dataUrl)).blob());
          const canvas = new OffscreenCanvas(image.width, image.height);
          const context = canvas.getContext('2d');
          context.drawImage(image, 0, 0);
          const pixels = context.getImageData(0, 0, image.width, image.height).data;
          let sum = 0, square = 0, n = 0;
          for (let i = 0; i < pixels.length; i += 16) {
            const luma = .2126 * pixels[i] + .7152 * pixels[i + 1] + .0722 * pixels[i + 2];
            sum += luma;
            square += luma * luma;
            n++;
          }
          const mean = sum / n;
          return { dataUrl, lumaStd: Math.sqrt(Math.max(0, square / n - mean * mean)) };
        }, { engine, yawDeg, pitchDeg, width, height });
        const png = Buffer.from(result.dataUrl.replace(/^data:image\/png;base64,/, ''), 'base64');
        assert.ok(png.length > 8 && png.subarray(1, 4).toString() === 'PNG', `Output non PNG per ${photo.role}`);
        assert.equal(png.readUInt32BE(16), width, `Larghezza PNG inattesa per ${photo.role}`);
        assert.equal(png.readUInt32BE(20), height, `Altezza PNG inattesa per ${photo.role}`);
        assert.ok(result.lumaStd > 2, `Render vuoto per ${engine}/${photo.role}`);
        const file = `${photo.role}.png`;
        await writeFile(path.join(out, engine, file), png);
        poses[engine].push({ role: photo.role, file, yawDeg, pitchDeg, width, height, fovDeg: info.fovDeg, engine, hair_state: hairState, info });
        console.log(engine, photo.role, `yaw ${yawDeg} pitch ${pitchDeg}`, `${width}x${height}`, `${Date.now() - started} ms`);
      }
    }
    for (const engine of engines) await writeFile(path.join(out, engine, 'poses.json'), JSON.stringify(poses[engine], null, 2));

    let commit = 'unknown';
    try {
      commit = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8' }).trim();
    } catch { /* not a git checkout */ }
    await writeFile(path.join(out, 'run.json'), JSON.stringify({
      app_url: url.href, hair_state: hairState, subject_id: manifest.subject_id, engines, gpu_renderer: gpu.renderer, gpu_samples: gpu.samples,
      timestamp: new Date().toISOString(), git_commit: commit,
    }, null, 2));

    assert.deepEqual(requests, [], 'external requests');
    assert.deepEqual(errors, [], 'browser errors');
    console.log('Bench render OK', out);
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
