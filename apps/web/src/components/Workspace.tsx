import { useEffect, useMemo, useRef, useState } from 'react';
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
  const [inspector, setInspector] = useState<'layers' | 'procedure'>('layers');
  const viewportRef = useRef<HTMLElement>(null);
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
    <main id="main" tabIndex={-1} className="workspace" data-testid="workspace">
      <header className="workspace-header" data-enter>
        <h1>Workspace</h1>
        <span className="workspace-study" title={manifest.study_id}>{manifest.study_id}</span>
      </header>
      <Toolbar />
      <div className="ws-body" data-inspector={inspector}>
        <section className="viewer" ref={viewportRef} tabIndex={-1} aria-labelledby="viewer-heading">
          <div className="viewer-head">
            <h2 id="viewer-heading">3D viewport</h2>
            <span>LPS · mm</span>
          </div>
          <div className={`center vps-${plans.length}`}>
            {plans.map((p) => (
              <Viewport key={p.id} vp={p} />
            ))}
            <LayerDrawer />
          </div>
        </section>
        <BottomBar />
        <div className="inspector-controls" role="group" aria-label="Workspace panels">
          <button type="button" aria-pressed={inspector === 'layers'} aria-controls="workspace-layers" onClick={() => setInspector('layers')}>Layers</button>
          <button type="button" aria-pressed={inspector === 'procedure'} aria-controls="workspace-procedure" onClick={() => setInspector('procedure')}>Procedure</button>
        </div>
        <aside id="workspace-layers" className="side left" aria-labelledby="layers-heading">
          <div className="side-head">
            <h2 id="layers-heading">Layers</h2>
            <span className="layer-count" aria-label={`${manifest.layers.length} layers`}>{manifest.layers.length}</span>
          </div>
          <LayerPanel />
        </aside>
        <aside id="workspace-procedure" className="side right" aria-labelledby="procedure-heading">
          <div className="side-head">
            <h2 id="procedure-heading">Procedure</h2>
          </div>
          <ProcedurePanel onPickPlane={() => {
            viewportRef.current?.focus({ preventScroll: true });
            viewportRef.current?.scrollIntoView?.({ block: 'nearest' });
          }} />
        </aside>
      </div>
    </main>
  );
}
