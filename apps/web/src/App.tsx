import { Component, useEffect, useState, type ReactNode } from 'react';
import { api } from './api/client';
import { ApiAccess } from './components/ApiAccess';
import { Intake } from './components/Intake';
import { StudyOverview } from './components/StudyOverview';
import { Workspace } from './components/Workspace';
import { closeStudy } from './store/actions';
import { useStudyStore } from './store/studyStore';

class Boundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error)
      return (
        <div className="page">
          <div className="alert error" role="alert">
            Something went wrong: {this.state.error.message}
          </div>
        </div>
      );
    return this.props.children;
  }
}

function Health() {
  const [state, setState] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    const c = new AbortController();
    api
      .health({ signal: c.signal })
      .then((h) => setState({ ok: h.status === 'ok', text: `API ${h.status} · engine ${h.engine_version}` }))
      .catch((e: unknown) => {
        if ((e as { name?: string })?.name !== 'AbortError') setState({ ok: false, text: 'API unreachable' });
      });
    return () => c.abort();
  }, []);
  return (
    <span className={`health ${state ? (state.ok ? 'ok' : 'bad') : ''}`} data-testid="api-health" role="status">
      <span className="dot" aria-hidden="true" />
      {state?.text ?? 'Checking API…'}
    </span>
  );
}

export function App() {
  const [connectionVersion, setConnectionVersion] = useState(0);
  const screen = useStudyStore((s) => s.screen);
  const manifest = useStudyStore((s) => s.manifest);
  const setScreen = useStudyStore((s) => s.setScreen);
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true" />
          Facial Digital Twin
        </div>
        <nav aria-label="Main">
          <button type="button" className={`navbtn${screen === 'intake' ? ' active' : ''}`} onClick={() => (manifest ? closeStudy() : setScreen('intake'))}>
            Studies
          </button>
          <button type="button" className={`navbtn${screen === 'overview' ? ' active' : ''}`} disabled={!manifest} onClick={() => setScreen('overview')}>
            Overview
          </button>
          <button type="button" className={`navbtn${screen === 'workspace' ? ' active' : ''}`} disabled={!manifest} data-testid="nav-workspace" onClick={() => setScreen('workspace')}>
            Workspace
          </button>
        </nav>
        <span className="spacer" />
        <ApiAccess onApply={() => { closeStudy(); setConnectionVersion((v) => v + 1); }} />
        <Health />
      </header>
      <Boundary key={connectionVersion}>
        {screen === 'intake' && <Intake />}
        {screen === 'overview' && <StudyOverview />}
        {screen === 'workspace' && <Workspace />}
      </Boundary>
    </div>
  );
}
