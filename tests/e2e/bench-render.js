// Accuracy benchmark: renders the reconstructed head at the pose of every photo in a subject manifest.
//   node tests/e2e/bench-render.js --subject <dir> --out <dir> [--engine fibres|legacy|both] [--height 1500] [--geometry v1|v2]
// Env: PARTED_TEST_URL (default http://127.0.0.1:4173/), PARTED_CHROME (default 'chrome'), PARTED_SOFTWARE=1.
// Yaw: 0 = frontal, positive = camera towards the subject's right side. Pitch: positive = camera above.
const assert = require('node:assert/strict');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const path = require('node:path');
const { buildModel, gitCommit, hairState, loadManifest, openSession, parseFlags, parseHeight, photoPose, photoSize } = require('./bench-lib');

function parseArgs(argv) {
  const args = parseFlags(argv, { engine: 'both', height: 1500, geometry: 'v2' }, ['subject', 'out']);
  args.height = parseHeight(args.height);
  assert.ok(['fibres', 'legacy', 'both'].includes(args.engine), '--engine deve essere fibres, legacy o both');
  return args;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const subject = path.resolve(args.subject);
  const out = path.resolve(args.out);
  const { manifest, construction, targets } = loadManifest(subject, await readFile(path.join(subject, 'manifest.json'), 'utf8'));
  const engines = args.engine === 'both' ? ['fibres', 'legacy'] : [args.engine];
  await mkdir(out, { recursive: true });

  const session = await openSession(args.geometry);
  const { browser, page, url, errors, requests, gpu } = session;
  try {
    const info = await buildModel(session, construction);

    const poses = {};
    for (const engine of engines) {
      poses[engine] = [];
      await mkdir(path.join(out, engine), { recursive: true });
    }
    for (const photo of targets) {
      const size = await photoSize(page, await readFile(photo.absolute));
      const { yawDeg, pitchDeg } = photoPose(photo, info);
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

    const commit = gitCommit();
    await writeFile(path.join(out, 'run.json'), JSON.stringify({
      app_url: url.href, geometry: args.geometry, hair_state: hairState, subject_id: manifest.subject_id, engines, gpu_renderer: gpu.renderer, gpu_samples: gpu.samples,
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
