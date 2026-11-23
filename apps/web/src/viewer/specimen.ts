import {
  ACESFilmicToneMapping, AmbientLight, BufferGeometry, DirectionalLight, DoubleSide, Group,
  LineBasicMaterial, LineSegments, MathUtils, Mesh, MeshStandardMaterial, OrthographicCamera,
  Plane, Scene, Vector3, WebGLRenderer,
} from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const cuts = { surface: -1.02, cutaway: -0.02, skeleton: 1.02 } as const;
export type SpecimenView = keyof typeof cuts;
export type Specimen = { show(view: SpecimenView): void; dispose(): void };

const startYaw = -0.32;

export async function mountSpecimen(
  canvas: HTMLCanvasElement,
  cancelled: () => boolean,
  onRenderFailure: () => void,
): Promise<Specimen | undefined> {
  // Display meshes sampled from the synthetic_face.py phantom, shared by all three views.
  const { scene: model } = await new GLTFLoader().loadAsync('/specimen/phantom.glb');
  const meshes: Mesh[] = [];
  model.traverse((object) => { if (object instanceof Mesh) meshes.push(object); });
  const sourceMaterials = new Set(meshes.flatMap(({ material }) => material));
  const releaseModel = () => {
    meshes.forEach(({ geometry }) => geometry.dispose());
    sourceMaterials.forEach((material) => material.dispose());
  };
  if (cancelled()) { releaseModel(); return; }

  const surface = model.getObjectByName('surface');
  const skeleton = model.getObjectByName('skeleton');
  if (!(surface instanceof Mesh) || !(skeleton instanceof Mesh)) {
    releaseModel();
    return;
  }
  const context = canvas.getContext('webgl2', { alpha: true, antialias: true, powerPreference: 'low-power' });
  if (!context) { releaseModel(); return; }
  let renderer: WebGLRenderer;
  try {
    renderer = new WebGLRenderer({ canvas, context, alpha: true, antialias: true });
  } catch {
    releaseModel();
    return;
  }

  let shaderFailed = false;
  renderer.debug.onShaderError = () => { shaderFailed = true; };
  renderer.localClippingEnabled = true;
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.75));
  const scene = new Scene();
  const camera = new OrthographicCamera();
  camera.position.set(0, 0, 6);
  camera.near = 0.1;
  camera.far = 15;
  scene.add(new AmbientLight(0xe0f6ef, 0.85));
  const light = (color: number, intensity: number, position: [number, number, number]) => {
    const source = new DirectionalLight(color, intensity);
    source.position.set(...position);
    scene.add(source);
  };
  light(0xf4fffa, 3.2, [-3, 4, 5]);
  light(0xa0f6ee, 2, [3, 1, -3]);
  light(0xffe0b7, 0.85, [2, -2, 4]);

  const specimen = new Group();
  specimen.add(model);
  scene.add(specimen);

  const split = new Plane(new Vector3(1, 0, 0));
  const skinCut = new Plane();
  const boneCut = new Plane();
  const skinPaint = new MeshStandardMaterial({
    color: 0x38938d, metalness: 0.33, roughness: 0.36, clippingPlanes: [skinCut], side: DoubleSide,
  });
  const bonePaint = new MeshStandardMaterial({
    color: 0xe2d7ba, metalness: 0.10, roughness: 0.48, clippingPlanes: [boneCut], side: DoubleSide,
  });
  surface.material = skinPaint;
  skeleton.material = bonePaint;

  const coordinates: Vector3[] = [];
  for (let line = 0; line <= 30; line++) {
    const y = -1.23 + line * 0.083;
    coordinates.push(new Vector3(0, y, -0.82), new Vector3(0, y, 1.10));
  }
  coordinates.push(new Vector3(0, -1.23, 1.10), new Vector3(0, 1.26, 1.10));
  const scanGeometry = new BufferGeometry().setFromPoints(coordinates);
  const scanPaint = new LineBasicMaterial({ color: 0x126c70, transparent: true, depthWrite: false });
  const scanner = new LineSegments(scanGeometry, scanPaint);
  specimen.add(scanner);

  let yaw = -0.64;
  let pitch = 0;
  let targetYaw = startYaw;
  let targetPitch = pitch;
  let cut: number = 0.22;
  let targetCut: number = cuts.cutaway;
  let animation = 0;
  let drag: { id: number; x: number; y: number } | undefined;
  const stage = canvas.parentElement!;

  const paint = () => {
    specimen.rotation.set(pitch, yaw, 0);
    specimen.updateMatrixWorld();
    split.constant = -cut;
    skinCut.copy(split).applyMatrix4(specimen.matrixWorld);
    boneCut.copy(skinCut).negate();
    scanner.position.x = cut;
    scanPaint.opacity = 0.46 * Math.max(0, 1 - Math.abs(cut) / 0.94);
    scanner.visible = scanPaint.opacity > 0;
    renderer.render(scene, camera);
    return !shaderFailed;
  };
  const draw = () => {
    const animate = () => {
      animation = 0;
      yaw = MathUtils.lerp(yaw, targetYaw, 0.17);
      pitch = MathUtils.lerp(pitch, targetPitch, 0.17);
      cut = MathUtils.lerp(cut, targetCut, 0.10);
      if (Math.max(Math.abs(yaw - targetYaw), Math.abs(pitch - targetPitch), Math.abs(cut - targetCut)) > 0.002) {
        animation = requestAnimationFrame(animate);
      } else {
        yaw = targetYaw;
        pitch = targetPitch;
        cut = targetCut;
      }
      if (!paint()) onRenderFailure();
    };
    if (!animation) animation = requestAnimationFrame(animate);
  };
  const resize = () => {
    const { clientWidth: width, clientHeight: height } = stage;
    if (!width || !height) return true;
    const half = 1.52;
    camera.left = -half * width / height;
    camera.right = -camera.left;
    camera.top = half;
    camera.bottom = -half;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    return paint();
  };
  const observer = new ResizeObserver(() => { if (!resize()) onRenderFailure(); });

  const rotate = (x: number, y: number) => {
    targetYaw += x;
    targetPitch = MathUtils.clamp(targetPitch + y, -0.7, 0.7);
    draw();
  };
  const startDrag = (event: PointerEvent) => {
    if (event.button !== 0 || !event.isPrimary) return;
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY };
    canvas.setPointerCapture(event.pointerId);
  };
  const move = (event: PointerEvent) => {
    if (drag?.id !== event.pointerId) return;
    rotate((event.clientX - drag.x) * 0.008, (event.clientY - drag.y) * 0.007);
    drag.x = event.clientX;
    drag.y = event.clientY;
  };
  const endDrag = (event: PointerEvent) => { if (drag?.id === event.pointerId) drag = undefined; };
  const keys = (event: KeyboardEvent) => {
    switch (event.key) {
      case 'ArrowLeft': rotate(-0.16, 0); break;
      case 'ArrowRight': rotate(0.16, 0); break;
      case 'ArrowUp': rotate(0, -0.16); break;
      case 'ArrowDown': rotate(0, 0.16); break;
      case 'Home': targetYaw = startYaw; targetPitch = 0; draw(); break;
      default: return;
    }
    event.preventDefault();
  };
  const lost = (event: Event) => { event.preventDefault(); onRenderFailure(); };
  const dispose = () => {
    cancelAnimationFrame(animation);
    observer.disconnect();
    canvas.removeEventListener('pointerdown', startDrag);
    canvas.removeEventListener('pointermove', move);
    canvas.removeEventListener('lostpointercapture', endDrag);
    canvas.removeEventListener('keydown', keys);
    canvas.removeEventListener('webglcontextlost', lost);
    releaseModel();
    skinPaint.dispose();
    bonePaint.dispose();
    scanGeometry.dispose();
    scanPaint.dispose();
    renderer.dispose();
    if (!canvas.isConnected) renderer.forceContextLoss();
  };
  if (!resize()) {
    dispose();
    return;
  }
  observer.observe(stage);
  canvas.addEventListener('pointerdown', startDrag);
  canvas.addEventListener('pointermove', move);
  canvas.addEventListener('lostpointercapture', endDrag);
  canvas.addEventListener('keydown', keys);
  canvas.addEventListener('webglcontextlost', lost);
  draw();

  return {
    show(view) { targetCut = cuts[view]; draw(); },
    dispose,
  };
}
