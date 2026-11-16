// Shared helpers for the real-browser e2e runner: start/stop the real API+web stack, pixel checks.
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');

const ROOT = path.resolve(__dirname, '..', '..');

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

async function waitHealth(base, timeoutMs = 60000) {
  const t0 = Date.now();
  for (;;) {
    try {
      const r = await fetch(`${base}/api/v1/health`);
      if (r.ok) return await r.json();
    } catch (_) { /* not up yet */ }
    if (Date.now() - t0 > timeoutMs) throw new Error('API did not become healthy');
    await new Promise((r) => setTimeout(r, 300));
  }
}

/** Start uvicorn serving apps/web/dist with a temporary data dir. */
async function startServer(extraEnv = {}) {
  const dataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'fdt-e2e-'));
  const port = await freePort();
  const py = path.join(ROOT, '.venv', 'bin', 'python');
  const env = { ...process.env, FDT_DATA_DIR: dataDir, FDT_WEB_DIST: path.join(ROOT, 'apps', 'web', 'dist') };
  delete env.FDT_API_TOKEN;
  Object.assign(env, extraEnv);
  const proc = spawn(py, ['-m', 'uvicorn', 'fdt_api.app:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'], {
    cwd: ROOT, env, stdio: ['ignore', 'pipe', 'pipe'],
  });
  let log = '';
  proc.stdout.on('data', (d) => (log += d));
  proc.stderr.on('data', (d) => (log += d));
  const base = `http://127.0.0.1:${port}`;
  try {
    await waitHealth(base);
  } catch (e) {
    proc.kill('SIGKILL');
    throw new Error(`${e.message}\n${log}`);
  }
  return {
    base, dataDir, getLog: () => log,
    async stop() {
      proc.kill('SIGTERM');
      await new Promise((r) => { proc.on('exit', r); setTimeout(() => { proc.kill('SIGKILL'); r(); }, 5000); });
      fs.rmSync(dataDir, { recursive: true, force: true });
    },
  };
}

/**
 * Fraction of pixels of a PNG buffer that differ from its own dominant background colour by more than `tol`
 * (max channel difference). Decoded in the page (no image library needed in node).
 */
async function nonBackgroundFraction(page, pngBuffer, tol = 18) {
  const b64 = pngBuffer.toString('base64');
  return page.evaluate(async ({ b64, tol }) => {
    const img = new Image();
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej; img.src = 'data:image/png;base64,' + b64; });
    const c = document.createElement('canvas');
    c.width = img.width; c.height = img.height;
    const ctx = c.getContext('2d');
    ctx.drawImage(img, 0, 0);
    const d = ctx.getImageData(0, 0, c.width, c.height).data;
    const n = c.width * c.height;
    // background = most frequent (quantised) colour of the canvas, not a single corner pixel
    const hist = new Map();
    for (let i = 0; i < n; i += 7) {
      const o = i * 4;
      const k = (d[o] >> 3) * 1024 + (d[o + 1] >> 3) * 32 + (d[o + 2] >> 3);
      hist.set(k, (hist.get(k) || 0) + 1);
    }
    let best = -1, bestN = 0;
    for (const [k, v] of hist) if (v > bestN) { best = k; bestN = v; }
    const bg = [((best >> 10) << 3) + 4, (((best >> 5) & 31) << 3) + 4, ((best & 31) << 3) + 4];
    let diff = 0;
    for (let i = 0; i < n; i++) {
      const o = i * 4;
      if (Math.max(Math.abs(d[o] - bg[0]), Math.abs(d[o + 1] - bg[1]), Math.abs(d[o + 2] - bg[2])) > tol) diff++;
    }
    return { fraction: diff / n, width: c.width, height: c.height, bg };
  }, { b64, tol });
}

module.exports = { ROOT, startServer, nonBackgroundFraction };
