import { useEffect, useMemo, useRef, useState } from 'react';
import { layerColor } from '../core/colors';
import type { Vec3 } from '../core/lps';
import { emptyStateMessage, resolveAppearance, type ViewportPlan } from '../core/viewModes';
import { useStudyStore } from '../store/studyStore';
import { cameraBus } from '../viewer/cameraBus';
import { meshRegistry } from '../viewer/meshRegistry';
import { ViewerEngine } from '../viewer/ViewerEngine';
import { engineRegistry } from '../viewer/engineRegistry';
import { Legend } from './Legend';

const round1 = (v: Vec3): Vec3 => [Math.round(v[0] * 10) / 10, Math.round(v[1] * 10) / 10, Math.round(v[2] * 10) / 10];

export function Viewport({ vp }: { vp: ViewportPlan }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [engine, setEngine] = useState<ViewerEngine | null>(null);
  const [glError, setGlError] = useState<string | null>(null);
  const [syncTick, setSyncTick] = useState(0);
  const autoFit = useRef(true);
  const lastFitToken = useRef(-1);

  const manifest = useStudyStore((s) => s.manifest);
  const meshVersion = useStudyStore((s) => s.meshVersion);
  const layerUi = useStudyStore((s) => s.layerUi);
  const soloId = useStudyStore((s) => s.soloId);
  const viewMode = useStudyStore((s) => s.viewMode);
  const clipping = useStudyStore((s) => s.clipping);
  const fitToken = useStudyStore((s) => s.fitToken);
  const cameraRequest = useStudyStore((s) => s.cameraRequest);
  const deformedLayerIds = useStudyStore((s) => s.deformedLayerIds);
  const scalarRanges = useStudyStore((s) => s.scalarRanges);
  const measurePoints = useStudyStore((s) => s.measurePoints);
  const measureMode = useStudyStore((s) => s.measureMode);
  const pickPlaneMode = useStudyStore((s) => s.pickPlaneMode);
  const plan = useStudyStore((s) => s.procedure?.plan ?? null);
  const meshStatus = useStudyStore((s) => s.meshStatus);

  const groupsKey = vp.groups.join('+');
  const layers = useMemo(() => manifest?.layers ?? [], [manifest]);

  // ---- engine lifecycle
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    let eng: ViewerEngine;
    try {
      eng = new ViewerEngine(el);
    } catch (e) {
      setGlError(e instanceof Error ? e.message : 'WebGL is not available');
      return;
    }
    eng.canvas.dataset.viewport = vp.id;
    engineRegistry.set(vp.id, eng);
    eng.onCameraChange = (pose) => cameraBus.publish(pose, vp.id);
    eng.onInteractStart = () => {
      autoFit.current = false;
    };
    const unsub = cameraBus.subscribe((pose, src) => {
      if (src !== vp.id) eng.setCameraPose(pose);
    });
    setEngine(eng);
    return () => {
      unsub();
      engineRegistry.delete(vp.id);
      setEngine(null);
      eng.dispose();
    };
  }, [vp.id]);

  // ---- sync meshes from registry
  useEffect(() => {
    if (!engine) return;
    const wanted = new Set<string>();
    for (const group of vp.groups) {
      for (const l of layers) {
        const g =
          group === 'deformed'
            ? (meshRegistry.getDeformed(l.id) ?? meshRegistry.getOriginal(l.id))
            : meshRegistry.getOriginal(l.id);
        if (!g) continue;
        wanted.add(`${group}:${l.id}`);
        if (engine.hasMesh(group, l.id) !== g) engine.setMesh(group, l.id, g, layerColor(l));
      }
    }
    for (const group of ['original', 'deformed']) {
      for (const id of engine.entryKeys(group)) if (!wanted.has(`${group}:${id}`)) engine.removeMesh(group, id);
    }
    engine.setScalarRanges(scalarRanges);
    setSyncTick((t) => t + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [engine, layers, meshVersion, groupsKey, scalarRanges]);

  // ---- appearance (single source of truth: core/viewModes.resolveAppearance)
  useEffect(() => {
    if (!engine) return;
    engine.setClipping({
      enabled: viewMode === 'cross_section',
      axis: clipping.axis,
      positionMm: clipping.position_mm,
      flip: clipping.flip,
    });
    const deformedSet = new Set(deformedLayerIds);
    for (const group of vp.groups) {
      const ap = resolveAppearance({
        mode: viewMode,
        layers,
        ui: layerUi,
        soloId,
        role: vp.roles[group] ?? 'normal',
        deformedLayerIds: deformedSet,
      });
      for (const l of layers) {
        const a = ap[l.id];
        if (a) engine.applyAppearance(group, l.id, a);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [engine, syncTick, layers, layerUi, soloId, viewMode, clipping, deformedLayerIds, groupsKey]);

  // ---- auto-fit (on request, and while the user has not touched the camera)
  useEffect(() => {
    if (!engine) return;
    if (lastFitToken.current !== fitToken) {
      lastFitToken.current = fitToken;
      autoFit.current = true;
    }
    if (autoFit.current) engine.fitToVisible();
  }, [engine, fitToken, syncTick, viewMode, soloId]);

  // ---- camera restore (session import)
  useEffect(() => {
    if (!engine || !cameraRequest) return;
    autoFit.current = false;
    engine.setCameraPose(cameraRequest.pose);
    cameraBus.latest = cameraRequest.pose;
  }, [engine, cameraRequest]);

  // ---- overlays
  useEffect(() => {
    engine?.setMeasurement(measurePoints);
  }, [engine, measurePoints]);

  useEffect(() => {
    if (!engine) return;
    if (plan && vp.groups.includes('original')) {
      engine.setPlaneMarker({ pointLps: plan.plane_point_mm, normalLps: plan.plane_normal, radiusMm: plan.roi_radius_mm });
    } else engine.setPlaneMarker(null);
  }, [engine, plan, groupsKey]);

  // ---- interaction
  useEffect(() => {
    if (!engine) return;
    engine.onClick = (x, y) => {
      const st = useStudyStore.getState();
      const byId = new Map((st.manifest?.layers ?? []).map((l) => [l.id, l]));
      if (st.pickPlaneMode) {
        const hit = engine.pick(x, y, (id, group) => group === 'original' && byId.get(id)?.anatomical_class === 'SKELETAL');
        if (hit) {
          st.patchPlan({ plane_point_mm: round1(hit.pointLps) });
          st.setPickPlaneMode(false);
          st.setLastPick({ layerId: hit.layerId, layerName: byId.get(hit.layerId)?.name ?? hit.layerId, point: hit.pointLps });
        }
        return;
      }
      const hit = engine.pick(x, y);
      if (st.measureMode) {
        if (hit) st.addMeasurePoint(hit.pointLps);
        return;
      }
      if (hit) {
        st.selectLayer(hit.layerId);
        st.setLastPick({ layerId: hit.layerId, layerName: byId.get(hit.layerId)?.name ?? hit.layerId, point: hit.pointLps });
      } else st.setLastPick(null);
    };
    return () => {
      engine.onClick = null;
    };
  }, [engine]);

  const empty = emptyStateMessage(viewMode, layers);
  const loading = Object.entries(meshStatus).some(([k, v]) => v.state === 'loading' && k.startsWith('o:'));
  const cursor = pickPlaneMode || measureMode ? 'crosshair' : 'grab';

  return (
    <div className="viewport" data-testid={`viewport-${vp.id}`} style={{ cursor }}>
      <div ref={containerRef} className="viewport-canvas" />
      {glError && (
        <div className="viewport-overlay error" role="alert">
          3D rendering unavailable: {glError}
        </div>
      )}
      {!glError && empty && (
        <div className="viewport-overlay" data-testid="viewport-empty" role="status">
          {empty}
        </div>
      )}
      <div className="viewport-interface">
        <div className="viewport-labels">
          {vp.label && <div className="viewport-tag">{vp.label}</div>}
          {!glError && !empty && loading && <div className="viewport-toast" role="status">Loading meshes…</div>}
        </div>
        <div className="viewport-hints" aria-live="polite">
          {pickPlaneMode && vp.groups.includes('original') && (
            <div className="viewport-hint" data-testid="pick-plane-hint">Click on the bone to set the osteotomy plane point</div>
          )}
          {measureMode && vp.id !== 'after' && <div className="viewport-hint">Measure: click two points on any surface</div>}
        </div>
      </div>
      {(viewMode === 'displacement' || viewMode === 'uncertainty') && vp.id === 'main' && <Legend kind={viewMode} />}
    </div>
  );
}
