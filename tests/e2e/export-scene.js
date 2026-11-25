// Exports the reconstructed scene in the parted-scene/1 format (schema/README.md) through the benchmark hook:
//   node tests/e2e/export-scene.js --subject <dir> --out <scene_dir> [--height 1500] [--geometry v1|v2]
// Writes scene.json, geometry.glb, skin_<node>.png, groom.bin and reference_web/<camera>.png / <camera>.nohair.png
// (web renders at the scene cameras, transparent background, hair visible / hidden).
// Cameras: front, right, left, back (pitch 0) plus the validation roles of the manifest.
// Env: PARTED_TEST_URL (default http://127.0.0.1:4173/), PARTED_CHROME (default 'chrome'), PARTED_SOFTWARE=1.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { mkdir, readFile, writeFile } = require('node:fs/promises');
const path = require('node:path');
const { buildModel, gitCommit, loadManifest, openSession, parseFlags, parseHeight, photoPose, photoSize } = require('./bench-lib');

const namePattern = /^[a-z0-9_]+$/;

async function main() {
  const args = parseFlags(process.argv.slice(2), { height: 1500, geometry: 'v2' }, ['subject', 'out']);
  const height = parseHeight(args.height);
  const subject = path.resolve(args.subject);
  const out = path.resolve(args.out);
  const { manifest, construction, targets } = loadManifest(subject, await readFile(path.join(subject, 'manifest.json'), 'utf8'));
  await mkdir(path.join(out, 'reference_web'), { recursive: true });

  const session = await openSession(args.geometry);
  const { browser, page, errors, requests } = session;
  try {
    const info = await buildModel(session, construction);

    const widthFor = async photo => {
      const size = await photoSize(page, await readFile(photo.absolute));
      return Math.max(1, Math.round(height * size.width / size.height));
    };
    const cameras = [];
    for (const photo of targets) {
      assert.ok(namePattern.test(photo.role), `Ruolo non valido come nome di camera: ${photo.role}`);
      cameras.push({ name: photo.role, ...photoPose(photo, info), width: await widthFor(photo), height });
    }
    if (!cameras.some(camera => camera.name === 'back')) {
      cameras.push({ name: 'back', yawDeg: info.yawDeg.back, pitchDeg: 0, width: await widthFor(construction.front), height });
    }

    // Web references first: scene.json lists them (with sha256) like every other file.
    const references = {};
    for (const camera of cameras) {
      for (const [suffix, hair] of [['', 'visible'], ['.nohair', 'hidden']]) {
        const started = Date.now();
        const result = await page.evaluate(async options => {
          const dataUrl = await window.__partedBench.renderView(options);
          const image = await createImageBitmap(await (await fetch(dataUrl)).blob());
          const canvas = new OffscreenCanvas(image.width, image.height);
          const context = canvas.getContext('2d');
          context.drawImage(image, 0, 0);
          const pixels = context.getImageData(0, 0, image.width, image.height).data;
          let clear = 0, solid = 0;
          for (let i = 3; i < pixels.length; i += 4) {
            if (pixels[i] === 0) clear++;
            else if (pixels[i] === 255) solid++;
          }
          const cornerAlpha = [0, image.width - 1].flatMap(x => [0, image.height - 1].map(y => pixels[(y * image.width + x) * 4 + 3]));
          return { dataUrl, clear: clear / (pixels.length / 4), solid: solid / (pixels.length / 4), cornerAlpha };
        }, { engine: 'fibres', yawDeg: camera.yawDeg, pitchDeg: camera.pitchDeg, width: camera.width, height: camera.height, hair, transparent: true });
        const png = Buffer.from(result.dataUrl.replace(/^data:image\/png;base64,/, ''), 'base64');
        assert.ok(png.length > 8 && png.subarray(1, 4).toString() === 'PNG', `Output non PNG per ${camera.name}${suffix}`);
        assert.equal(png.readUInt32BE(16), camera.width, `Larghezza PNG inattesa per ${camera.name}${suffix}`);
        assert.equal(png.readUInt32BE(20), camera.height, `Altezza PNG inattesa per ${camera.name}${suffix}`);
        assert.deepEqual(result.cornerAlpha, [0, 0, 0, 0], `Sfondo non trasparente per ${camera.name}${suffix}`);
        assert.ok(result.solid > .05, `Soggetto assente in ${camera.name}${suffix}`);
        const file = `reference_web/${camera.name}${suffix}.png`;
        await writeFile(path.join(out, file), png);
        references[file] = png.toString('base64');
        console.log(file, `${camera.width}x${camera.height}`, `transparent ${(result.clear * 100).toFixed(1)}%`, `${Date.now() - started} ms`);
      }
    }

    const started = Date.now();
    const files = await page.evaluate(options => window.__partedBench.exportScene(options), {
      cameras, commit: gitCommit(), subjectId: manifest.subject_id, synthetic: manifest.synthetic === true, extraFiles: references,
    });
    for (const [file, base64] of Object.entries(files)) {
      await mkdir(path.dirname(path.join(out, file)), { recursive: true });
      await writeFile(path.join(out, file), Buffer.from(base64, 'base64'));
    }
    const scene = JSON.parse(await readFile(path.join(out, 'scene.json'), 'utf8'));
    for (const entry of scene.files) {
      const bytes = await readFile(path.join(out, entry.path));
      assert.equal(bytes.length, entry.bytes, `Dimensione errata: ${entry.path}`);
      assert.equal(createHash('sha256').update(bytes).digest('hex'), entry.sha256, `sha256 errato: ${entry.path}`);
    }
    for (const file of [...Object.keys(files).filter(file => file !== 'scene.json'), ...Object.keys(references)]) {
      assert.ok(scene.files.some(entry => entry.path === file), `File non elencato in scene.json: ${file}`);
    }
    console.log('scene', scene.nodes.map(node => node.name).join(','), `curves ${scene.hair.curve_count}`, `points ${scene.hair.point_count}`, `${Date.now() - started} ms`);
    for (const entry of scene.files) console.log(' ', entry.path, entry.bytes);

    assert.deepEqual(requests, [], 'external requests');
    assert.deepEqual(errors, [], 'browser errors');
    console.log('Export scene OK', out);
  } finally {
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
