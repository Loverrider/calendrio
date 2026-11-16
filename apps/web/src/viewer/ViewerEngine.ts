import {
  AmbientLight,
  Box3,
  BufferGeometry,
  CanvasTexture,
  CircleGeometry,
  Color,
  DirectionalLight,
  DoubleSide,
  FrontSide,
  Group,
  HemisphereLight,
  Line,
  LineBasicMaterial,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  OrthographicCamera,
  PerspectiveCamera,
  Plane,
  Quaternion,
  Raycaster,
  Scene,
  Sphere,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  Vector2,
  Vector3,
  WebGLRenderer,
  Float32BufferAttribute,
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Vec3 } from '../api/types';
import type { AnatomicalAxis } from '../core/lps';
import { clipPlaneThree, lpsToThree, lpsToThreeMatrix, threeToLps } from '../core/lps';
import type { CameraPoseLps } from '../core/session';
import type { ColorMode } from '../core/viewModes';
import { applyScalarColors, getScalarAttribute } from './scalars';

export interface MeshAppearance {
  visible: boolean;
  opacity: number;
  depthWrite: boolean;
  renderOrder: number;
  colorMode: ColorMode;
}

export interface ClipSettings {
  enabled: boolean;
  axis: AnatomicalAxis;
  positionMm: number;
  flip: boolean;
}

export interface PickHit {
  layerId: string;
  group: string;
  pointLps: Vec3;
  distance: number;
}

export interface PlaneMarker {
  pointLps: Vec3;
  normalLps: Vec3;
  radiusMm: number;
}

interface Entry {
  layerId: string;
  group: string;
  mesh: Mesh;
  material: MeshStandardMaterial;
  baseColor: Color;
}

type ScalarRanges = { displacement: [number, number] | null; uncertainty: [number, number] | null };

const BG = 0x0b0f14;

/**
 * Plain-three viewer. All GL-dependent logic lives here, behind a small imperative surface, so the
 * React layer and the unit tests never need a WebGL context. Geometries are owned by MeshRegistry;
 * this class disposes materials, helper geometry, textures, controls and the renderer.
 */
export class ViewerEngine {
  readonly canvas: HTMLCanvasElement;
  private renderer: WebGLRenderer;
  private scene = new Scene();
  private camera = new PerspectiveCamera(35, 1, 1, 5000);
  private controls: OrbitControls;
  private root = new Group(); // carries the LPS -> three matrix (the only place it is applied)
  private overlay = new Group(); // measurement / plane markers, child of root => LPS coordinates
  private entries = new Map<string, Entry>();
  private clipPlane = new Plane(new Vector3(-1, 0, 0), 0);
  private clip: ClipSettings = { enabled: false, axis: 'sagittal', positionMm: 0, flip: false };
  private ranges: ScalarRanges = { displacement: null, uncertainty: null };
  private raycaster = new Raycaster();
  private disposed = false;
  private raf = 0;
  private dirty = true;
  private ro: ResizeObserver | null = null;
  private applying = false;
  private sceneRadius = 100;

  // gizmo
  private gizmoScene = new Scene();
  private gizmoCam = new OrthographicCamera(-1.6, 1.6, 1.6, -1.6, 0.1, 10);
  private gizmoGroup = new Group();
  private gizmoDisposables: { dispose(): void }[] = [];
  private static readonly GIZMO_PX = 96;

  // markers
  private markerGeo = new SphereGeometry(1, 16, 12);
  private markerMat = new MeshBasicMaterial({ color: 0xffd23f, depthTest: false });
  private lineMat = new LineBasicMaterial({ color: 0xffd23f, depthTest: false });
  private lineGeo: BufferGeometry | null = null;
  private planeDisc: Mesh | null = null;
  private planeMat = new MeshBasicMaterial({
    color: 0x32d1b4,
    transparent: true,
    opacity: 0.35,
    side: DoubleSide,
    depthTest: false,
  });

  onCameraChange: ((pose: CameraPoseLps) => void) | null = null;
  onClick: ((clientX: number, clientY: number) => void) | null = null;
  onInteractStart: (() => void) | null = null;

  private pointerDown: { x: number; y: number; t: number } | null = null;
  private listeners: Array<[string, (e: PointerEvent) => void]> = [];

  constructor(private container: HTMLElement) {
    // preserveDrawingBuffer stays off: screenshots render then read the canvas synchronously.
    this.renderer = new WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setClearColor(BG, 1);
    this.renderer.localClippingEnabled = true;
    this.renderer.autoClear = false;
    this.canvas = this.renderer.domElement;
    this.canvas.style.display = 'block';
    this.canvas.style.width = '100%';
    this.canvas.style.height = '100%';
    this.canvas.setAttribute('data-testid', 'viewport-canvas');
    container.appendChild(this.canvas);

    this.root.matrixAutoUpdate = false;
    this.root.matrix.copy(lpsToThreeMatrix());
    this.root.matrixWorldNeedsUpdate = true;
    this.root.add(this.overlay);
    this.scene.add(this.root);

    // Neutral 3-point lighting + hemisphere, attached to the camera so it follows the view.
    this.scene.add(this.camera);
    const hemi = new HemisphereLight(0xdfe8f5, 0x1a1d24, 0.55);
    const key = new DirectionalLight(0xffffff, 1.5);
    key.position.set(2, 3, 4);
    const fill = new DirectionalLight(0xdbe6ff, 0.6);
    fill.position.set(-3, 1, 3);
    const rim = new DirectionalLight(0xffffff, 0.8);
    rim.position.set(0, 2, -4);
    const amb = new AmbientLight(0xffffff, 0.12);
    for (const l of [key, fill, rim]) {
      this.camera.add(l);
      this.camera.add(l.target);
      l.target.position.set(0, 0, -1);
    }
    this.scene.add(hemi, amb);

    // Default camera: on +z (three) looking at the origin => faces the patient's anterior side.
    this.camera.position.set(0, 0, 500);
    this.camera.up.set(0, 1, 0);
    this.controls = new OrbitControls(this.camera, this.canvas);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener('change', this.handleControlsChange);
    this.controls.addEventListener('start', this.handleStart);

    this.buildGizmo();
    this.bindPointer();
    this.ro = new ResizeObserver(() => this.resize());
    this.ro.observe(container);
    this.resize();
    this.raf = requestAnimationFrame(this.loop);
  }

  // ---------------------------------------------------------------- lifecycle

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    cancelAnimationFrame(this.raf);
    this.ro?.disconnect();
    for (const [t, fn] of this.listeners) this.canvas.removeEventListener(t, fn as EventListener);
    this.listeners = [];
    this.controls.removeEventListener('change', this.handleControlsChange);
    this.controls.removeEventListener('start', this.handleStart);
    this.controls.dispose();
    for (const e of this.entries.values()) {
      this.root.remove(e.mesh);
      e.material.dispose();
    }
    this.entries.clear();
    this.clearMarkers();
    this.markerGeo.dispose();
    this.markerMat.dispose();
    this.lineMat.dispose();
    this.planeMat.dispose();
    this.planeDisc?.geometry.dispose();
    for (const d of this.gizmoDisposables) d.dispose();
    this.gizmoDisposables = [];
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    this.canvas.remove();
  }

  private resize = (): void => {
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.dirty = true;
  };

  private loop = (): void => {
    if (this.disposed) return;
    this.raf = requestAnimationFrame(this.loop);
    const moved = this.controls.update();
    if (this.dirty || moved) this.renderNow();
  };

  invalidate(): void {
    this.dirty = true;
  }

  private renderNow(): void {
    this.dirty = false;
    const r = this.renderer;
    const size = r.getSize(new Vector2());
    r.setScissorTest(false);
    r.setViewport(0, 0, size.x, size.y);
    r.clear();
    r.render(this.scene, this.camera);
    // orientation gizmo
    const px = ViewerEngine.GIZMO_PX;
    this.gizmoCam.position.copy(this.camera.position).sub(this.controls.target).normalize().multiplyScalar(5);
    this.gizmoCam.up.copy(this.camera.up);
    this.gizmoCam.lookAt(0, 0, 0);
    r.setScissorTest(true);
    r.setViewport(8, 8, px, px);
    r.setScissor(8, 8, px, px);
    r.clearDepth();
    r.render(this.gizmoScene, this.gizmoCam);
    r.setScissorTest(false);
  }

  /** Render synchronously and return a PNG data URL (works without preserveDrawingBuffer). */
  screenshot(): string {
    this.renderNow();
    return this.canvas.toDataURL('image/png');
  }

  /** Render synchronously; caller may immediately drawImage(canvas). */
  renderForCapture(): HTMLCanvasElement {
    this.renderNow();
    return this.canvas;
  }

  // ---------------------------------------------------------------- meshes

  private key(group: string, layerId: string) {
    return `${group}:${layerId}`;
  }

  hasMesh(group: string, layerId: string): BufferGeometry | undefined {
    return this.entries.get(this.key(group, layerId))?.mesh.geometry;
  }

  /** Register (or replace) a mesh. The geometry is borrowed, never disposed here. */
  setMesh(group: string, layerId: string, geometry: BufferGeometry, color: string): void {
    const k = this.key(group, layerId);
    this.removeMesh(group, layerId);
    const material = new MeshStandardMaterial({ color: new Color(color), roughness: 0.62, metalness: 0.04 });
    const mesh = new Mesh(geometry, material);
    mesh.matrixAutoUpdate = true;
    mesh.frustumCulled = true;
    this.root.add(mesh);
    this.entries.set(k, { layerId, group, mesh, material, baseColor: new Color(color) });
    this.dirty = true;
  }

  removeMesh(group: string, layerId: string): void {
    const k = this.key(group, layerId);
    const e = this.entries.get(k);
    if (!e) return;
    this.root.remove(e.mesh);
    e.material.dispose();
    this.entries.delete(k);
    this.dirty = true;
  }

  entryKeys(group: string): string[] {
    return [...this.entries.values()].filter((e) => e.group === group).map((e) => e.layerId);
  }

  setScalarRanges(r: ScalarRanges): void {
    this.ranges = r;
  }

  applyAppearance(group: string, layerId: string, a: MeshAppearance): void {
    const e = this.entries.get(this.key(group, layerId));
    if (!e) return;
    const g = e.mesh.geometry;
    let colorMode: ColorMode = a.colorMode;
    if (colorMode !== 'solid') {
      const range = this.ranges[colorMode];
      const ok =
        range !== null &&
        getScalarAttribute(g, colorMode) !== undefined &&
        applyScalarColors(g, colorMode, range);
      if (!ok) colorMode = 'solid';
    }
    const m = e.material;
    const useVC = colorMode !== 'solid';
    if (m.vertexColors !== useVC) {
      m.vertexColors = useVC;
      m.needsUpdate = true;
    }
    m.color.set(useVC ? 0xffffff : e.baseColor);
    const transparent = a.opacity < 1;
    if (m.transparent !== transparent) {
      m.transparent = transparent;
      m.needsUpdate = true;
    }
    m.opacity = a.opacity;
    m.depthWrite = a.depthWrite;
    const side = this.clip.enabled ? DoubleSide : FrontSide;
    if (m.side !== side) {
      m.side = side;
      m.needsUpdate = true;
    }
    m.clippingPlanes = this.clip.enabled ? [this.clipPlane] : [];
    e.mesh.renderOrder = a.renderOrder;
    e.mesh.visible = a.visible;
    this.dirty = true;
  }

  /** Must be called before applyAppearance in the same pass so materials pick up the plane. */
  setClipping(c: ClipSettings): void {
    this.clip = c;
    const p = clipPlaneThree(c.axis, c.positionMm, c.flip);
    this.clipPlane.normal.set(p.normal[0], p.normal[1], p.normal[2]);
    this.clipPlane.constant = p.constant;
    for (const e of this.entries.values()) {
      const side = c.enabled ? DoubleSide : FrontSide;
      if (e.material.side !== side) {
        e.material.side = side;
        e.material.needsUpdate = true;
      }
      e.material.clippingPlanes = c.enabled ? [this.clipPlane] : [];
    }
    this.dirty = true;
  }

  // ---------------------------------------------------------------- camera

  private visibleBox(): Box3 {
    const box = new Box3();
    for (const e of this.entries.values()) {
      if (!e.mesh.visible) continue;
      e.mesh.updateWorldMatrix(true, false);
      box.union(new Box3().setFromObject(e.mesh));
    }
    return box;
  }

  /** Fit the camera to the bounding box of visible layers, keeping the current view direction. */
  fitToVisible(): void {
    this.root.updateMatrixWorld(true);
    const box = this.visibleBox();
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new Sphere());
    this.sceneRadius = Math.max(sphere.radius, 1);
    const dir = this.camera.position.clone().sub(this.controls.target);
    if (dir.lengthSq() < 1e-9) dir.set(0, 0, 1);
    dir.normalize();
    const fov = (this.camera.fov * Math.PI) / 180;
    const fitH = sphere.radius / Math.sin(fov / 2);
    const fitW = sphere.radius / Math.sin(Math.atan(Math.tan(fov / 2) * this.camera.aspect));
    const dist = Math.max(fitH, fitW) * 1.08;
    this.controls.target.copy(sphere.center);
    this.camera.position.copy(sphere.center).addScaledVector(dir, dist);
    this.camera.near = Math.max(0.1, dist - sphere.radius * 3);
    this.camera.far = dist + sphere.radius * 4;
    this.camera.updateProjectionMatrix();
    this.controls.minDistance = sphere.radius * 0.2;
    this.controls.maxDistance = dist * 6;
    this.controls.update();
    this.rebuildMarkerScale();
    this.emitCamera();
    this.dirty = true;
  }

  getCameraPose(): CameraPoseLps {
    return {
      position: threeToLps(this.camera.position.toArray()),
      target: threeToLps(this.controls.target.toArray()),
    };
  }

  /** Apply a pose without echoing it back through onCameraChange. */
  setCameraPose(p: CameraPoseLps): void {
    this.applying = true;
    try {
      this.camera.position.fromArray(lpsToThree(p.position));
      this.controls.target.fromArray(lpsToThree(p.target));
      const dist = this.camera.position.distanceTo(this.controls.target);
      if (dist > 0) {
        this.camera.near = Math.max(0.1, dist - this.sceneRadius * 3);
        this.camera.far = dist + this.sceneRadius * 4;
        this.camera.updateProjectionMatrix();
        this.controls.minDistance = this.sceneRadius * 0.2;
        this.controls.maxDistance = Math.max(this.controls.maxDistance, dist * 2);
      }
      this.camera.lookAt(this.controls.target);
      this.controls.update();
    } finally {
      this.applying = false;
    }
    this.dirty = true;
  }

  private handleControlsChange = (): void => {
    this.dirty = true;
    if (!this.applying) this.emitCamera();
  };

  private handleStart = (): void => {
    this.onInteractStart?.();
  };

  private emitCamera(): void {
    this.onCameraChange?.(this.getCameraPose());
  }

  // ---------------------------------------------------------------- picking

  private raycastable(): Mesh[] {
    const out: Mesh[] = [];
    for (const e of this.entries.values()) if (e.mesh.visible && e.material.opacity > 0.05) out.push(e.mesh);
    return out;
  }

  /** Ray-cast a client coordinate. Returns layer id + point in LPS mm (clipped-away hits are skipped). */
  pick(clientX: number, clientY: number, filter?: (layerId: string, group: string) => boolean): PickHit | null {
    const rect = this.canvas.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return null;
    const ndc = new Vector2(((clientX - rect.left) / rect.width) * 2 - 1, -(((clientY - rect.top) / rect.height) * 2 - 1));
    this.root.updateMatrixWorld(true);
    this.raycaster.setFromCamera(ndc, this.camera);
    const hits = this.raycaster.intersectObjects(this.raycastable(), false);
    for (const h of hits) {
      if (this.clip.enabled && this.clipPlane.distanceToPoint(h.point) < 0) continue;
      const entry = [...this.entries.values()].find((e) => e.mesh === h.object);
      if (!entry) continue;
      if (filter && !filter(entry.layerId, entry.group)) continue;
      return {
        layerId: entry.layerId,
        group: entry.group,
        pointLps: threeToLps(h.point.toArray()),
        distance: h.distance,
      };
    }
    return null;
  }

  private bindPointer(): void {
    const add = (t: string, fn: (e: PointerEvent) => void) => {
      this.canvas.addEventListener(t, fn as EventListener);
      this.listeners.push([t, fn]);
    };
    add('pointerdown', (e) => {
      this.pointerDown = { x: e.clientX, y: e.clientY, t: performance.now() };
    });
    add('pointerup', (e) => {
      const d = this.pointerDown;
      this.pointerDown = null;
      if (!d || e.button !== 0) return;
      if (Math.hypot(e.clientX - d.x, e.clientY - d.y) > 4 || performance.now() - d.t > 500) return;
      this.onClick?.(e.clientX, e.clientY);
    });
  }

  // ---------------------------------------------------------------- markers (LPS space)

  private rebuildMarkerScale(): void {
    for (const c of this.overlay.children) {
      if ((c as Mesh).isMesh && c !== this.planeDisc) c.scale.setScalar(this.markerRadius());
    }
  }

  private markerRadius(): number {
    return Math.max(0.6, this.sceneRadius * 0.012);
  }

  private clearMarkers(): void {
    for (const c of [...this.overlay.children]) {
      if (c === this.planeDisc) continue;
      this.overlay.remove(c);
    }
    this.lineGeo?.dispose();
    this.lineGeo = null;
  }

  /** Draw measurement endpoints (LPS mm) and the connecting line. */
  setMeasurement(points: Vec3[]): void {
    this.clearMarkers();
    for (const p of points) {
      const m = new Mesh(this.markerGeo, this.markerMat);
      m.position.set(p[0], p[1], p[2]);
      m.scale.setScalar(this.markerRadius());
      m.renderOrder = 999;
      this.overlay.add(m);
    }
    if (points.length === 2) {
      this.lineGeo = new BufferGeometry();
      this.lineGeo.setAttribute('position', new Float32BufferAttribute([...points[0], ...points[1]], 3));
      const line = new Line(this.lineGeo, this.lineMat);
      line.renderOrder = 998;
      this.overlay.add(line);
    }
    this.dirty = true;
  }

  /** Show/hide the osteotomy plane disc (LPS mm). */
  setPlaneMarker(m: PlaneMarker | null): void {
    if (!m) {
      if (this.planeDisc) this.planeDisc.visible = false;
      this.dirty = true;
      return;
    }
    if (!this.planeDisc) {
      this.planeDisc = new Mesh(new CircleGeometry(1, 48), this.planeMat);
      this.planeDisc.renderOrder = 900;
      this.overlay.add(this.planeDisc);
    }
    const n = new Vector3(...m.normalLps);
    if (n.lengthSq() < 1e-12) {
      this.planeDisc.visible = false;
      return;
    }
    this.planeDisc.visible = true;
    this.planeDisc.position.set(...m.pointLps);
    this.planeDisc.quaternion.copy(new Quaternion().setFromUnitVectors(new Vector3(0, 0, 1), n.normalize()));
    this.planeDisc.scale.setScalar(Math.max(1, m.radiusMm));
    this.dirty = true;
  }

  // ---------------------------------------------------------------- gizmo

  private buildGizmo(): void {
    const axes: Array<{ dir: Vec3; label: string; color: string }> = [
      // three-space directions: +x = L, +y = S, +z = A
      { dir: [1, 0, 0], label: 'L', color: '#ff6b6b' },
      { dir: [-1, 0, 0], label: 'R', color: '#b04a4a' },
      { dir: [0, 1, 0], label: 'S', color: '#6bd47a' },
      { dir: [0, -1, 0], label: 'I', color: '#3f8a4a' },
      { dir: [0, 0, 1], label: 'A', color: '#6ba8ff' },
      { dir: [0, 0, -1], label: 'P', color: '#4a6fb0' },
    ];
    for (const a of axes) {
      const pos = new Vector3(...a.dir).multiplyScalar(1.15);
      if (a.label === 'L' || a.label === 'S' || a.label === 'A') {
        const g = new BufferGeometry();
        g.setAttribute('position', new Float32BufferAttribute([0, 0, 0, ...a.dir.map((v) => v * 0.9)], 3));
        const mat = new LineBasicMaterial({ color: new Color(a.color) });
        this.gizmoGroup.add(new Line(g, mat));
        this.gizmoDisposables.push(g, mat);
      }
      const tex = this.labelTexture(a.label, a.color);
      const sm = new SpriteMaterial({ map: tex, depthTest: false, transparent: true });
      const sp = new Sprite(sm);
      sp.position.copy(pos);
      sp.scale.setScalar(0.62);
      this.gizmoGroup.add(sp);
      this.gizmoDisposables.push(tex, sm);
    }
    this.gizmoScene.add(this.gizmoGroup);
  }

  private labelTexture(text: string, color: string): CanvasTexture {
    const c = document.createElement('canvas');
    c.width = c.height = 64;
    const ctx = c.getContext('2d');
    if (ctx) {
      ctx.fillStyle = 'rgba(15,20,28,0.85)';
      ctx.beginPath();
      ctx.arc(32, 32, 28, 0, Math.PI * 2);
      ctx.fill();
      ctx.lineWidth = 3;
      ctx.strokeStyle = color;
      ctx.stroke();
      ctx.fillStyle = '#fff';
      ctx.font = 'bold 34px system-ui, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, 32, 34);
    }
    return new CanvasTexture(c);
  }
}
