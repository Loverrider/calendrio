// Helpers shared by the benchmark scripts (bench-render.js, export-scene.js).
// Env: PARTED_TEST_URL (default http://127.0.0.1:4173/), PARTED_CHROME (default 'chrome'), PARTED_SOFTWARE=1.
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const path = require('node:path');
const { chromium } = require('playwright');

const constructionRoles = ['front', 'right', 'left'];
// Parted always renders the Middle Part cut, never the subject's current hair (a future mode will write 'current').
const hairState = 'middle_part_cut';

// "--key value" pairs; `required` names must be present.
function parseFlags(argv, defaults, required) {
  const args = { ...defaults };
  for (let i = 0; i < argv.length; i += 2) {
    const key = argv[i], value = argv[i + 1];
    if (!key.startsWith('--') || value === undefined) throw new Error(`Argomento non valido: ${key}`);
    args[key.slice(2)] = value;
  }
  for (const name of required) if (!args[name]) throw new Error(`Manca --${name}`);
  return args;
}

function parseHeight(value) {
  const height = Number(value);
  assert.ok(Number.isInteger(height) && height >= 64 && height <= 6000, '--height deve essere un intero tra 64 e 6000');
  return height;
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

function gitCommit() {
  try {
    return execFileSync('git', ['rev-parse', 'HEAD'], { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8' }).trim();
  } catch { return 'unknown'; }
}

// Launches Chrome, blocks every external origin and opens the app with the benchmark hook.
// geometry: 'v2' (default, perspective multi-view fit) or 'v1' (original head fit, ?geometry=v1).
async function openSession(geometry = 'v2') {
  assert.ok(['v1', 'v2'].includes(geometry), '--geometry deve essere v1 o v2');
  const url = new URL(process.env.PARTED_TEST_URL || 'http://127.0.0.1:4173/');
  url.searchParams.set('bench', '1');
  if (geometry === 'v1') url.searchParams.set('geometry', 'v1');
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
    return { browser, page, url, errors, requests, gpu, ready };
  } catch (error) {
    await browser.close();
    throw error;
  }
}

// The three construction photos go through the normal file inputs (order: front, right, left); returns __partedBench.info().
async function buildModel(session, construction) {
  const { page, ready } = session;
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
  return page.evaluate(() => window.__partedBench.info());
}

// Decode in the page (no dependencies); createImageBitmap applies the EXIF orientation like the app does.
function photoSize(page, bytes) {
  return page.evaluate(async base64 => {
    const binary = atob(base64);
    const data = Uint8Array.from(binary, c => c.charCodeAt(0));
    const bitmap = await createImageBitmap(new Blob([data]));
    const result = { width: bitmap.width, height: bitmap.height };
    bitmap.close();
    return result;
  }, bytes.toString('base64'));
}

// Pose of a manifest photo: construction views use the app's standard views, validation views their nominal pose.
function photoPose(photo, info) {
  const isConstruction = photo.use === 'construction' && constructionRoles.includes(photo.role);
  const yawDeg = isConstruction ? info.yawDeg[photo.role] : photo.nominal_yaw_deg ?? 0;
  const pitchDeg = isConstruction ? 0 : photo.nominal_pitch_deg ?? 0;
  assert.ok(Number.isFinite(yawDeg) && Number.isFinite(pitchDeg), `Posa non valida per ${photo.role}`);
  return { yawDeg, pitchDeg };
}

module.exports = { constructionRoles, hairState, parseFlags, parseHeight, loadManifest, gitCommit, openSession, buildModel, photoSize, photoPose };
