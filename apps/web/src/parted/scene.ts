import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { buildHead } from './head';
import { middlePart } from './middlePart';
import { fibreGroom, generateGroom, renderBudget } from './fibreGroom';
import { groomSurface } from './groomSurface';
import type { GroomData } from './groom';
import { renderPortrait } from './renderPortrait';
import { exportSceneFiles, stageLightSpecs } from './sceneExport';
import {
  benchCameraPosition, benchEnabled, cameraFovDeg, cameraTarget, homeDistanceFor, minHomeDistance, widthFitFactor, yawFromTheta,
} from './benchCamera';
import type { BenchExportOptions, BenchInfo, BenchRenderOptions, PartedBench } from './benchCamera';
import { demoHair } from './hairProfile';
import type { HairProfile } from './hairProfile';
import { analyze, cleanForGeometry } from './vision';
import { fitGeometry } from './geometry/fitScan';
import { geometryV2 } from './geometry/mode';
import type { Photos } from './vision';

export type ViewAngle = 'front' | 'right' | 'left' | 'back';
export type HairEngine = 'fibres' | 'legacy';
export type Head = Awaited<ReturnType<typeof createHead>>;

export async function createHead(photos: Photos, progress: (message: string) => void) {
  const analysed = await analyze(photos, progress);
  if (!geometryV2()) return buildHead(analysed);
  const inputs = cleanForGeometry(analysed);
  return buildHead(inputs, await fitGeometry(inputs, progress));
}

const viewPositions: Record<ViewAngle, number> = {
  front: 0, right: -Math.PI / 2, left: Math.PI / 2, back: Math.PI,
};
const viewElevation = .034;

const blobToDataUrl = (blob: Blob) => new Promise<string>((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result as string);
  reader.onerror = () => reject(reader.error ?? new Error('Impossibile leggere il PNG.'));
  reader.readAsDataURL(blob);
});

function stageLights(scene: THREE.Scene) {
  const { hemisphere, key: keySpec, fill: fillSpec } = stageLightSpecs;
  scene.add(new THREE.HemisphereLight(hemisphere.sky, hemisphere.ground, hemisphere.intensity));
  const key = new THREE.DirectionalLight(keySpec.color, keySpec.intensity);
  key.position.set(...keySpec.position);
  scene.add(key);
  const fill = new THREE.DirectionalLight(fillSpec.color, fillSpec.intensity);
  fill.position.set(...fillSpec.position);
  scene.add(fill);
}

export function mountViewer(host: HTMLElement, head: Head, onOrbit: () => void, onContextLost: () => void) {
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(cameraFovDeg, 1, .05, 30);
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'high-performance' });
  const budget = renderBudget(renderer);
  renderer.setPixelRatio(budget.pixelRatio);
  renderer.setClearColor(0, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.domElement.setAttribute('aria-label', 'Testa 3D con taglio Middle Part');
  renderer.domElement.setAttribute('role', 'img');
  host.appendChild(renderer.domElement);
  scene.add(head.group);
  stageLights(scene);
  const hair = new THREE.Group();
  scene.add(hair);
  const gl = renderer.getContext();
  const samples = gl.getParameter(gl.SAMPLES) as number;
  const lifetime = new AbortController();
  let update: AbortController | undefined;
  let surface: ReturnType<typeof groomSurface> | undefined;
  let preview: ReturnType<typeof fibreGroom> | undefined;
  let legacy: ReturnType<typeof middlePart> | undefined;
  let previewKey = '';
  let legacyKey = '';
  let active: HairEngine = 'fibres';
  let activeProfile = demoHair;
  // Only the current profile is retained. Orbit and camera exports reuse the same groom.
  let finalData: { key: string; data: GroomData } | undefined;
  let exporting = false;
  const drawingSize = new THREE.Vector2();
  const keyFor = (profile: HairProfile) => `${profile.type}/${profile.fibre}`;
  const contextLost = () => {
    lifetime.abort(new Error('Contesto grafico perso.'));
    update?.abort();
    onContextLost();
  };
  renderer.domElement.addEventListener('webglcontextlost', contextLost);
  renderer.debug.onShaderError = (context, _program, vertex, fragment) => {
    console.error('Parted shader', context.getShaderInfoLog(vertex), context.getShaderInfoLog(fragment));
    throw new Error('Impossibile inizializzare il materiale dei capelli su questa GPU.');
  };

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(...cameraTarget);
  controls.enablePan = false;
  controls.enableDamping = false;
  controls.minPolarAngle = .36;
  controls.maxPolarAngle = 2.27;
  controls.minDistance = 2.35;
  controls.maxDistance = 6.1;
  controls.rotateSpeed = .77;
  const render = () => {
    if (lifetime.signal.aborted) return;
    if (active === 'fibres') preview?.prepare(renderer, renderer.getDrawingBufferSize(drawingSize).y, samples);
    head.setScalpShadow(active === 'fibres' ? preview?.scalpShadow() : undefined);
    renderer.render(scene, camera);
  };
  let transition = 0;
  let zoomTarget: number | undefined;
  const stopMotion = () => {
    cancelAnimationFrame(transition);
    zoomTarget = undefined;
  };
  const startOrbit = () => {
    stopMotion();
    onOrbit();
  };
  const homeDistance = () => Math.max(minHomeDistance, widthFitFactor * host.clientHeight / Math.max(1, host.clientWidth));
  camera.position.set(-1.30, .73, homeDistance());
  controls.update();
  controls.addEventListener('change', render);
  controls.addEventListener('start', startOrbit);
  const resize = () => {
    if (!host.clientWidth || !host.clientHeight) return;
    renderer.setSize(host.clientWidth, host.clientHeight, false);
    camera.aspect = host.clientWidth / host.clientHeight;
    camera.updateProjectionMatrix();
    render();
  };
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  resize();

  let benchHook: PartedBench | undefined;
  const viewer = {
    async setHair(profile: HairProfile, engine: HairEngine) {
      lifetime.signal.throwIfAborted();
      update?.abort();
      const current = new AbortController();
      update = current;
      const key = keyFor(profile);
      if (engine === 'legacy') {
        if (!legacy || legacyKey !== key) {
          const next = middlePart(head.scalp, head.hairColor, head.skinColor, profile);
          legacy?.dispose();
          legacy = next;
          legacyKey = key;
        }
        hair.clear().add(legacy.group);
      } else {
        if (!preview || previewKey !== key) {
          surface ??= groomSurface(head);
          const detail = budget.preview;
          const data = await generateGroom(surface, profile, detail.count, current.signal);
          current.signal.throwIfAborted();
          let next = fibreGroom(data, surface, head.fibreColor, detail, true);
          try {
            next.prepare(renderer, renderer.getDrawingBufferSize(drawingSize).y, samples);
          } catch {
            next.dispose();
            lifetime.signal.throwIfAborted();
            next = fibreGroom(data, surface, head.fibreColor, { count: Math.min(7500, detail.count), segments: 12, shadow: 0 }, true);
          }
          preview?.dispose();
          preview = next;
          previewKey = key;
        }
        hair.clear().add(preview.mesh);
      }
      active = engine;
      activeProfile = profile;
      if (key !== finalData?.key) finalData = undefined;
      head.setLegacyTaper(engine === 'legacy');
      render();
    },
    async exportPortrait(progress: (message: string) => void, signal: AbortSignal,
      pose?: { camera: THREE.PerspectiveCamera; width: number; height: number; hair?: 'visible' | 'hidden'; transparent?: boolean }) {
      if (exporting) throw new Error('Un rendering è già in corso.');
      exporting = true;
      const controller = new AbortController();
      const abort = () => controller.abort();
      lifetime.signal.addEventListener('abort', abort, { once: true });
      signal.addEventListener('abort', abort, { once: true });
      const exportSignal = controller.signal;
      if (lifetime.signal.aborted || signal.aborted) abort();
      const key = keyFor(activeProfile);
      const exportCamera = pose?.camera ?? camera.clone();
      const size = pose ? { width: pose.width, height: pose.height, transparent: pose.transparent === true } : {};
      const hairHidden = pose?.hair === 'hidden';
      stopMotion();
      const exportScene = new THREE.Scene();
      exportScene.add(head.group.clone());
      stageLights(exportScene);
      if (hairHidden) head.setLegacyTaper(false);
      else if (active === 'legacy' && legacy) exportScene.add(legacy.group.clone());
      const run = async (detail: typeof budget.final, sampleCount: number) => {
        let groom: ReturnType<typeof fibreGroom> | undefined;
        try {
          if (active === 'fibres' && surface && !hairHidden) {
            if (finalData?.key !== key || finalData.data.count !== detail.count) {
              progress('Preparazione delle fibre');
              finalData = { key, data: await generateGroom(surface, activeProfile, detail.count, exportSignal) };
            }
            groom = fibreGroom(finalData.data, surface, head.fibreColor, detail, false);
            exportScene.add(groom.mesh);
          }
          return await renderPortrait(renderer, exportScene, exportCamera, { ...detail, samples: sampleCount, ...size },
            exportSignal, fraction => progress(`Rendering ${Math.round(fraction * 100)}%`),
            (height, samples) => {
              groom?.prepare(renderer, height, samples);
              head.setScalpShadow(groom?.scalpShadow());
            });
        } finally {
          head.setScalpShadow(active === 'fibres' ? preview?.scalpShadow() : undefined);
          if (groom) {
            exportScene.remove(groom.mesh);
            groom.dispose();
          }
        }
      };
      try {
        try {
          return await run(budget.final, budget.samples);
        } catch {
          exportSignal.throwIfAborted();
          progress('Nuovo tentativo con memoria ridotta');
          return await run({ count: 20000, segments: 18, shadow: 512, height: 1500, supersample: 1, tile: 512 }, 0);
        }
      } finally {
        if (hairHidden) head.setLegacyTaper(active === 'legacy');
        signal.removeEventListener('abort', abort);
        lifetime.signal.removeEventListener('abort', abort);
        exporting = false;
      }
    },
    view(angle: ViewAngle) {
      stopMotion();
      const target = controls.target;
      const origin = new THREE.Spherical().setFromVector3(camera.position.clone().sub(target));
      const distance = homeDistance();
      const rotation = Math.atan2(Math.sin(viewPositions[angle] - origin.theta), Math.cos(viewPositions[angle] - origin.theta));
      const started = performance.now();
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      function tick(now: number) {
        const t = reduce ? 1 : Math.min(1, (now - started) / 450);
        const step = 1 - (1 - t) ** 3;
        const position = new THREE.Spherical(
          THREE.MathUtils.lerp(origin.radius, distance, step),
          THREE.MathUtils.lerp(origin.phi, Math.PI / 2 - viewElevation, step),
          origin.theta + rotation * step,
        );
        camera.position.setFromSpherical(position).add(target);
        controls.update();
        if (t < 1) transition = requestAnimationFrame(tick);
      }
      tick(started);
    },
    zoom(factor: number) {
      const offset = camera.position.clone().sub(controls.target);
      const origin = offset.length();
      const axis = offset.normalize();
      const distance = THREE.MathUtils.clamp((zoomTarget ?? origin) * factor, controls.minDistance, controls.maxDistance);
      stopMotion();
      zoomTarget = distance;
      const started = performance.now();
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      function tick(now: number) {
        const t = reduce ? 1 : Math.min(1, (now - started) / 310);
        const step = 1 - (1 - t) ** 3;
        camera.position.copy(controls.target).addScaledVector(axis, THREE.MathUtils.lerp(origin, distance, step));
        controls.update();
        if (t < 1) transition = requestAnimationFrame(tick);
        else zoomTarget = undefined;
      }
      tick(started);
    },
    dispose() {
      if (benchHook && window.__partedBench === benchHook) delete window.__partedBench;
      lifetime.abort();
      update?.abort();
      stopMotion();
      hair.clear();
      preview?.dispose();
      legacy?.dispose();
      observer.disconnect();
      controls.dispose();
      renderer.domElement.removeEventListener('webglcontextlost', contextLost);
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    },
  };

  if (benchEnabled()) {
    // Benchmark only: arbitrary-pose renders through the same pipeline as the HD export. The viewer camera is never touched.
    const info = (): BenchInfo => ({
      fovDeg: cameraFovDeg,
      target: [...cameraTarget],
      distance: minHomeDistance,
      distanceRule: `max(${minHomeDistance}, ${widthFitFactor} * height / width)`,
      up: 'y',
      yawDeg: {
        front: yawFromTheta(viewPositions.front), right: yawFromTheta(viewPositions.right),
        left: yawFromTheta(viewPositions.left), back: Math.abs(yawFromTheta(viewPositions.back)),
      },
      standardViewPitchDeg: viewElevation * 180 / Math.PI,
      yawConvention: '0 = frontal; positive = camera towards the subject right side (right +90, left -90, back 180)',
      pitchConvention: 'positive = camera above the target, looking down',
    });
    benchHook = {
      ready: () => !lifetime.signal.aborted && hair.children.length > 0 && (active === 'fibres' ? !!preview : !!legacy),
      info,
      async renderView(options: BenchRenderOptions) {
        const { engine, yawDeg, pitchDeg, width, height, hair: hairMode = 'visible', transparent = false } = options;
        if (hairMode !== 'visible' && hairMode !== 'hidden') throw new Error(`Stato dei capelli sconosciuto: ${String(hairMode)}`);
        if (engine !== 'fibres' && engine !== 'legacy') throw new Error(`Motore sconosciuto: ${String(engine)}`);
        if (![yawDeg, pitchDeg].every(Number.isFinite) || !(width >= 1) || !(height >= 1) || !Number.isInteger(width) || !Number.isInteger(height)) {
          throw new Error('Parametri di rendering non validi.');
        }
        if (lifetime.signal.aborted) throw new Error('Contesto grafico perso.');
        const aspect = width / height;
        const poseCamera = new THREE.PerspectiveCamera(cameraFovDeg, aspect, camera.near, camera.far);
        poseCamera.position.fromArray(benchCameraPosition(yawDeg, pitchDeg, homeDistanceFor(aspect)));
        poseCamera.lookAt(...cameraTarget);
        poseCamera.updateMatrixWorld();
        const previous = { engine: active, profile: activeProfile };
        try {
          if (active !== engine) await viewer.setHair(activeProfile, engine);
          const { blob } = await viewer.exportPortrait(() => {}, new AbortController().signal,
            { camera: poseCamera, width, height, hair: hairMode, transparent });
          return await blobToDataUrl(blob);
        } finally {
          if (active !== previous.engine && !lifetime.signal.aborted) {
            await viewer.setHair(previous.profile, previous.engine).catch(() => undefined);
          }
        }
      },
      async exportScene(options: BenchExportOptions) {
        if (lifetime.signal.aborted) throw new Error('Contesto grafico perso.');
        if (exporting) throw new Error('Un rendering è già in corso.');
        const previous = { engine: active, profile: activeProfile };
        try {
          if (active !== 'fibres') await viewer.setHair(activeProfile, 'fibres');
          if (!surface) throw new Error('Superficie del cuoio capelluto non disponibile.');
          // The same HD groom (profile, detail, seeds) that the HD portrait export uses.
          const detail = budget.final;
          const key = keyFor(activeProfile);
          const exportSignal = new AbortController().signal;
          if (finalData?.key !== key || finalData.data.count !== detail.count) {
            finalData = { key, data: await generateGroom(surface, activeProfile, detail.count, exportSignal) };
          }
          exporting = true;
          const extraFiles: Record<string, Uint8Array> = {};
          for (const [path, base64] of Object.entries(options.extraFiles ?? {})) {
            extraFiles[path] = Uint8Array.from(atob(base64), character => character.charCodeAt(0));
          }
          const files = await exportSceneFiles({
            renderer, head, groom: finalData.data, detail: budget.profile, cameras: options.cameras, near: camera.near, far: camera.far,
            commit: options.commit, subjectId: options.subjectId, synthetic: options.synthetic, extraFiles,
          });
          const encoded: Record<string, string> = {};
          for (const [path, bytes] of Object.entries(files)) {
            encoded[path] = (await blobToDataUrl(new Blob([bytes]))).replace(/^data:[^,]*,/, '');
          }
          return encoded;
        } finally {
          exporting = false;
          if (active !== previous.engine && !lifetime.signal.aborted) {
            await viewer.setHair(previous.profile, previous.engine).catch(() => undefined);
          }
        }
      },
    };
    window.__partedBench = benchHook;
  }
  return viewer;
}
