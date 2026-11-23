import * as THREE from 'three';
import { allocateGroom, fillGroom, strandPoints, strandsPerRow, type GroomData, type GroomSurface } from './groom';
import { fibreMaterials, keyDirection } from './fibreMaterial';
import type { HairProfile } from './hairProfile';

const nextFrame = () => new Promise<void>(resolve => requestAnimationFrame(() => resolve()));

export async function generateGroom(surface: GroomSurface, profile: HairProfile, count: number, signal: AbortSignal) {
  signal.throwIfAborted();
  try {
    return await new Promise<GroomData>((resolve, reject) => {
      const worker = new Worker(new URL('./groom.worker.ts', import.meta.url), { type: 'module' });
      const done = () => {
        worker.terminate();
        signal.removeEventListener('abort', abort);
      };
      const abort = () => { done(); reject(signal.reason); };
      signal.addEventListener('abort', abort, { once: true });
      worker.onmessage = event => { done(); resolve(event.data); };
      worker.onerror = event => {
        event.preventDefault();
        done();
        reject(new Error('Generazione parallela dei capelli non disponibile.'));
      };
      worker.onmessageerror = () => { done(); reject(new Error('Dati delle fibre non leggibili.')); };
      try {
        worker.postMessage({ surface, profile, count });
      } catch (error) {
        done();
        reject(error);
      }
    });
  } catch {
    signal.throwIfAborted();
    const groom = allocateGroom(count);
    for (let start = 0; start < count; start += 512) {
      await nextFrame();
      signal.throwIfAborted();
      fillGroom(surface, profile, groom, start, Math.min(count, start + 512));
    }
    return groom;
  }
}

export type RenderBudget = ReturnType<typeof renderBudget>;

export function renderBudget(renderer: THREE.WebGLRenderer) {
  const gl = renderer.getContext();
  const info = gl.getExtension('WEBGL_debug_renderer_info');
  const device = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : '';
  const memory = (navigator as Navigator & { deviceMemory?: number }).deviceMemory;
  const software = /SwiftShader|llvmpipe|WARP|Software|Microsoft Basic Render/i.test(device);
  const low = software || (memory !== undefined && memory <= 4) || renderer.capabilities.maxTextureSize < 4096;
  const desktop = !low && /NVIDIA|Radeon RX|Intel.*Arc|Apple M/i.test(device);
  return {
    profile: low ? 'low' : desktop ? 'desktop' : 'standard',
    pixelRatio: Math.min(1.75, Math.max(desktop ? 1.5 : 1, window.devicePixelRatio)),
    preview: { count: low ? 12000 : desktop ? 36000 : 20000, segments: low ? 14 : 20, shadow: low ? 384 : 768 },
    final: {
      count: low ? 32000 : desktop ? 98000 : 62000,
      segments: low ? 21 : 32, shadow: low ? 640 : 1200,
      height: low ? 1800 : 3000, supersample: low ? 1 : 2, tile: low ? 720 : 1000,
    },
    samples: Math.min(renderer.capabilities.maxSamples, low ? 2 : 4),
  };
}

type Detail = Pick<RenderBudget['final'], 'count' | 'segments' | 'shadow'>;

export function fibreGroom(data: GroomData, surface: GroomSurface, pigment: THREE.Color, detail: Detail, draft: boolean) {
  const knots = new THREE.DataTexture(data.knots, strandPoints * strandsPerRow, data.height, THREE.RGBAFormat, THREE.FloatType);
  knots.needsUpdate = true;
  const geometry = new THREE.InstancedBufferGeometry();
  const vertices: number[] = [];
  const indices: number[] = [];
  for (let i = 0; i <= detail.segments; i++) {
    vertices.push(-1, i, 0, 1, i, 0);
    const a = i * 2;
    if (i) indices.push(a - 2, a - 1, a, a - 1, a + 1, a);
  }
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
  geometry.setIndex(indices);
  geometry.instanceCount = Math.min(data.count, detail.count);
  const { scalp } = surface;
  const center = new THREE.Vector3(scalp.x, scalp.y, scalp.z);
  // The lower-density preview slightly widens sampling coverage to preserve the silhouette.
  const coverageScale = draft ? Math.min(3, 77000 / geometry.instanceCount) : 1;
  const material = fibreMaterials(knots, pigment, center, detail.segments, coverageScale, draft);
  const visible = new THREE.Mesh(geometry, material.visible);
  const shadow = new THREE.Mesh(geometry, material.shadow);
  visible.frustumCulled = false;
  shadow.frustumCulled = false;
  // Explicitly use the same instance count and guide buffer in both passes.
  const shadowScene = new THREE.Scene();
  shadowScene.add(shadow);
  const extent = Math.max(scalp.rx, scalp.ry, scalp.rz) * 1.68;
  const lightCamera = new THREE.OrthographicCamera(-extent, extent, extent, -extent, 2 - extent, 2 + extent);
  lightCamera.position.copy(center).addScaledVector(keyDirection, 2);
  lightCamera.lookAt(center);
  lightCamera.updateMatrixWorld(true);
  material.visible.uniforms.shadowMatrix.value.multiplyMatrices(lightCamera.projectionMatrix, lightCamera.matrixWorldInverse);
  let depth: THREE.WebGLRenderTarget | undefined;
  return {
    mesh: visible,
    scalpShadow() {
      return depth && { texture: depth.texture, matrix: material.visible.uniforms.shadowMatrix.value as THREE.Matrix4 };
    },
    prepare(renderer: THREE.WebGLRenderer, pixelHeight: number, samples: number) {
      material.visible.uniforms.pixelHeight.value = pixelHeight;
      material.visible.uniforms.coverageMSAA.value = Number(samples > 1);
      material.visible.alphaToCoverage = samples > 1;
      if (depth || !detail.shadow) return;
      const size = Math.min(detail.shadow, renderer.capabilities.maxTextureSize);
      const target = new THREE.WebGLRenderTarget(size, size, { depthBuffer: false });
      const previous = renderer.getRenderTarget();
      const color = renderer.getClearColor(new THREE.Color());
      const alpha = renderer.getClearAlpha();
      try {
        material.shadow.uniforms.pixelHeight.value = size;
        renderer.setClearColor(0, 0);
        renderer.setRenderTarget(target);
        renderer.render(shadowScene, lightCamera);
        if (renderer.getContext().isContextLost()) throw new Error('Contesto grafico perso.');
        depth = target;
        material.visible.uniforms.deepShadow.value = target.texture;
        material.visible.uniforms.shadowEnabled.value = 1;
        material.visible.uniforms.shadowTexel.value = 1 / size;
      } catch (error) {
        target.dispose();
        throw error;
      } finally {
        renderer.setRenderTarget(previous);
        renderer.setClearColor(color, alpha);
      }
    },
    dispose() {
      depth?.dispose();
      geometry.dispose();
      knots.dispose();
      material.visible.dispose();
      material.shadow.dispose();
    },
  };
}
