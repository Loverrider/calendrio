import { useEffect, useMemo } from 'react';
import { viewportPlan } from '../core/viewModes';
import { useStudyStore } from '../store/studyStore';
import { loadOriginalMeshes } from '../viewer/meshRegistry';
import { BottomBar } from './BottomBar';
import { LayerDrawer } from './LayerDrawer';
import { LayerPanel } from './LayerPanel';
import { ProcedurePanel } from './ProcedurePanel';
import { Toolbar } from './Toolbar';
import { Viewport } from './Viewport';

export function Workspace() {
  const manifest = useStudyStore((s) => s.manifest);
  const viewMode = useStudyStore((s) => s.viewMode);
  const layout = useStudyStore((s) => s.beforeAfterLayout);
  const hasSim = useStudyStore((s) => s.simulation !== null);
  const setScreen = useStudyStore((s) => s.setScreen);
  const studyId = manifest?.study_id;

  useEffect(() => {
    if (!manifest) return;
    const ctrl = new AbortController();
    const st = useStudyStore.getState();
    void loadOriginalMeshes(manifest.study_id, manifest.layers, { setStatus: st.setMeshStatus, bump: st.bumpMeshVersion }, ctrl.signal);
    return () => ctrl.abort();
    // reload only when the study changes
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [studyId]);

  const plans = useMemo(() => viewportPlan(viewMode, layout, hasSim), [viewMode, layout, hasSim]);

  if (!manifest) return null;
  return (
    <div className="workspace" data-testid="workspace">
      <Toolbar />
      <div className="ws-body">
        <aside className="side left" aria-label="Layers">
          <div className="side-head">
            <h2>Layers</h2>
            <button type="button" className="btn small ghost" onClick={() => setScreen('overview')}>
              Overview
            </button>
          </div>
          <LayerPanel />
        </aside>
        <main className={`center vps-${plans.length}`} aria-label="3D viewport">
          {plans.map((p) => (
            <Viewport key={p.id} vp={p} />
          ))}
          <LayerDrawer />
        </main>
        <aside className="side right" aria-label="Procedure">
          <div className="side-head">
            <h2>Procedure</h2>
          </div>
          <ProcedurePanel />
        </aside>
      </div>
      <BottomBar />
    </div>
  );
}
