import { Component, lazy, Suspense, useEffect, useRef, useState, type ReactNode } from 'react';
import { api } from './api/client';
import { ApiAccess } from './components/ApiAccess';
import { Intake } from './components/Intake';
import { closeStudy } from './store/actions';
import { useStudyStore, type Screen } from './store/studyStore';
import { useIntakeMotion } from './useIntakeMotion';

const StudyOverview = lazy(() => import('./components/StudyOverview').then((m) => ({ default: m.StudyOverview })));
const Workspace = lazy(() => import('./components/Workspace').then((m) => ({ default: m.Workspace })));
const screens = { intake: 'Studies', overview: 'Overview', workspace: 'Workspace' } as const;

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
    <span className={`health ${state ? (state.ok ? 'ok' : 'bad') : ''}`} data-testid="api-health" role="status" title={state?.text}>
      <span className="dot" aria-hidden="true" />
      {state?.text ?? 'Checking API…'}
    </span>
  );
}

export function App() {
  const [connectionVersion, setConnectionVersion] = useState(0);
  const [menuOpen, setMenuOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);
  const access = useRef<HTMLDetailsElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const jumpTo = useRef<'main' | 'workflow' | 'studies' | null>(null);
  const screen = useStudyStore((s) => s.screen);
  const manifest = useStudyStore((s) => s.manifest);
  const setScreen = useStudyStore((s) => s.setScreen);

  useIntakeMotion(screen === 'intake');

  useEffect(() => {
    if (screen === 'intake' && jumpTo.current) {
      const target = document.getElementById(jumpTo.current);
      target?.scrollIntoView();
      target?.focus({ preventScroll: true });
      jumpTo.current = null;
    } else if (window.scrollY) {
      window.scrollTo(0, 0);
    }
  }, [screen]);

  useEffect(() => {
    if (!menuOpen) return;
    const area = content.current;
    const desktop = window.matchMedia('(min-width: 681px)');
    const closeMenu = () => setMenuOpen(false);
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { closeMenu(); toggle.current?.focus(); }
    };
    if (area) area.inert = true;
    document.body.classList.add('menu-visible');
    desktop.addEventListener('change', closeMenu);
    window.addEventListener('keydown', escape);
    return () => {
      if (area) area.inert = false;
      document.body.classList.remove('menu-visible');
      desktop.removeEventListener('change', closeMenu);
      window.removeEventListener('keydown', escape);
    };
  }, [menuOpen]);

  const navigate = (next: Screen, anchor: 'main' | 'workflow' | 'studies' = 'studies') => {
    setMenuOpen(false);
    if (next !== 'intake') { setScreen(next); return; }
    if (screen === 'intake') {
      requestAnimationFrame(() => {
        const target = document.getElementById(anchor);
        target?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' });
        target?.focus({ preventScroll: true });
      });
    } else {
      jumpTo.current = anchor;
      closeStudy();
    }
  };
  return (
    <div className="app" data-screen={screen}>
      <header className="topbar nav nav--mega">
        <a className="skip-link" href="#main" onClick={() => setMenuOpen(false)}>Skip to content</a>
        <div className="site-wrap wrap nav__bar header-inner">
          <button className="brand nav__logo" type="button" onClick={() => navigate('intake', 'main')} aria-label="Anatomic Visibility home">
            <span className="brand-initial" aria-hidden="true">A</span>
            <span>Anatomic Visibility</span>
          </button>
          <button className="menu-toggle nav__toggle" type="button" ref={toggle} aria-expanded={menuOpen} aria-controls="app-navigation"
            aria-label={menuOpen ? 'Close navigation' : 'Open navigation'} onClick={() => setMenuOpen(!menuOpen)}>
            <span aria-hidden="true" />
          </button>
          <nav id="app-navigation" className={menuOpen ? 'app-nav is-open' : 'app-nav'} aria-label="Main">
            {screen === 'intake' ? (
              <>
                <a className="navbtn nav__link" href="#main" onClick={() => setMenuOpen(false)}>Anatomy</a>
                <a className="navbtn nav__link" href="#workflow" onClick={() => setMenuOpen(false)}>Workflow</a>
                <a className="navbtn nav__link" href="#studies" onClick={() => setMenuOpen(false)}>Studies</a>
              </>
            ) : (
              (Object.keys(screens) as Screen[]).map((item) => (
                <button type="button" key={item} className="navbtn nav__link" aria-current={screen === item ? 'page' : undefined}
                  disabled={item !== 'intake' && !manifest} data-testid={item === 'workspace' ? 'nav-workspace' : undefined}
                  onClick={() => navigate(item)}>
                  {screens[item]}
                </button>
              ))
            )}
          </nav>
          <div className="header-tools nav__actions">
            <Health />
            <ApiAccess details={access} onApply={() => setConnectionVersion((version) => version + 1)} />
          </div>
        </div>
      </header>
      <div className="screen-content" ref={content}>
      <Boundary key={screen}>
        <Suspense fallback={<div className="screen-loading" role="status">Opening {screens[screen].toLowerCase()}…</div>}>
        {screen === 'intake' && <Intake connectionVersion={connectionVersion} onRequestAccess={() => { if (access.current) access.current.open = true; }} />}
        {screen === 'overview' && <StudyOverview />}
        {screen === 'workspace' && <Workspace />}
        </Suspense>
      </Boundary>
      </div>
    </div>
  );
}
