import { useEffect, useRef, useState } from 'react';
import { HairLab } from './HairLab';
import { demoHair } from './hairProfile';
import type { HairProfile } from './hairProfile';
import { photoIssue } from './hairScan';
import { angleNames, angles, demoPhotos } from './vision';
import type { Angle, Photos } from './vision';
import type { HairEngine, Head, ViewAngle, mountViewer } from './scene';
import './studio.css';

const icons = {
  arrow: <><path d="M4 12h15"/><path d="m13 6 6 6-6 6"/></>,
  orbit: <><ellipse cx="12" cy="12" rx="9" ry="4" transform="rotate(-24 12 12)"/><path d="M13 4c3 1 4 5 3 9s-3 6-5 7"/></>,
  plus: <path d="M5 12h14M12 5v14"/>,
  minus: <path d="M5 12h14"/>,
  lock: <><rect x="6" y="10" width="12" height="10" rx="2"/><path d="M9 10V7a3 3 0 0 1 6 0v3m-3 4v2"/></>,
  check: <path d="m5 12 4 4L19 6"/>,
  photo: <><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9" r="1.5"/><path d="m4 17 5-4 3 2 4-5 5 5"/></>,
};

function Icon({ name, size = 19 }: { name: keyof typeof icons; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.55" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{icons[name]}</svg>;
}

function Pose({ angle }: { angle: Angle }) {
  return <svg width="36" height="40" viewBox="0 0 40 44" fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {angle === 'front' ? <>
      <path d="M11 19v-3a9 9 0 1 1 18 0v3c2-1 3 0 3 2s-1 4-3 4c-1 5-5 9-9 9s-8-4-9-9c-2 0-3-2-3-4s1-3 3-2Z"/>
      <path d="M16 20h1m6 0h1m-4 1-1 5h2m-3 3h4"/>
    </> : <g transform={angle === 'left' ? 'translate(40 0) scale(-1 1)' : undefined}>
      <path d="M13 34c1-5 0-6-2-10-3-6-1-14 4-17 6-4 14-1 15 6 .2 2 0 4 3 8l-3 2v5c0 3-2 4-8 3l-1 5"/>
      <path d="M19 23c-4 0-4-6-1-6 2 0 3 2 2 4m6-3h1m0 7h2"/>
    </g>}
  </svg>;
}

function PhotoSlot({ angle, file, disabled, onChange }: {
  angle: Angle; file?: File; disabled: boolean; onChange: (angle: Angle, file: File) => void;
}) {
  const [url, setUrl] = useState<string>();
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const label = `${file ? 'Sostituisci' : 'Carica'} ${angleNames[angle].toLowerCase()}`;
  useEffect(() => {
    if (!file) {
      setUrl(undefined);
      return;
    }
    const next = URL.createObjectURL(file);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);

  return <div className={`photo-slot${over ? ' is-over' : ''}${url ? ' has-photo' : ''}`}
    onDragOver={event => {
      event.preventDefault();
      if (!disabled) setOver(true);
    }}
    onDragLeave={() => setOver(false)}
    onDrop={event => {
      event.preventDefault();
      setOver(false);
      const dropped = event.dataTransfer.files[0];
      if (!disabled && dropped) onChange(angle, dropped);
    }}>
    <input ref={input} type="file" accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp" hidden disabled={disabled}
      aria-label={label}
      onChange={event => {
        const selected = event.currentTarget.files?.[0];
        if (selected) onChange(angle, selected);
        event.currentTarget.value = '';
      }} />
    <button type="button" className="photo-frame" onClick={() => input.current?.click()} disabled={disabled}
      aria-label={label} aria-describedby="photo-hint">
      {url ? <img src={url} alt="" /> : <Pose angle={angle} />}
      <span className="slot-icon"><Icon name={url ? 'check' : 'plus'} size={13} /></span>
    </button>
    <span className="photo-name">{angleNames[angle]}</span>
  </div>;
}

type Model = { head: Head; demo: boolean };
const viewButtons: Array<{ key: ViewAngle; label: string }> = [
  { key: 'right', label: 'Destra' },
  { key: 'front', label: 'Fronte' },
  { key: 'left', label: 'Sinistra' },
  { key: 'back', label: 'Retro' },
];

function Viewer({ model, busy, message, onRetry, profile }: {
  model?: Model; busy: boolean; message: string; onRetry: () => void; profile: HairProfile;
}) {
  const host = useRef<HTMLDivElement>(null);
  const viewer = useRef<ReturnType<typeof mountViewer>>();
  const renderRequest = useRef<AbortController>();
  const [angle, setAngle] = useState<ViewAngle>();
  const [mountedModel, setMountedModel] = useState<Model>();
  const [displayed, setDisplayed] = useState<{ model: Model; engine: HairEngine; profile: HairProfile }>();
  const [error, setError] = useState('');
  const [engine, setEngine] = useState<HairEngine>('fibres');
  const [groomError, setGroomError] = useState('');
  const [renderStatus, setRenderStatus] = useState('');
  const [rendering, setRendering] = useState(false);
  const ready = !!model && mountedModel === model;
  const hairReady = ready && displayed?.model === model && displayed.engine === engine && displayed.profile === profile;
  const groomBusy = ready && !hairReady && !groomError;
  const groom = groomBusy ? 'Preparazione del taglio' : groomError;
  useEffect(() => {
    if (!model) return;
    let cancelled = false;
    setAngle(undefined);
    setError('');
    setGroomError('');
    void import('./scene').then(({ mountViewer }) => {
      if (cancelled || !host.current) return;
      viewer.current = mountViewer(host.current, model.head, () => setAngle(undefined),
        () => setError('Il browser ha perso il contesto grafico. Ricarica la pagina per riprendere.'));
      setMountedModel(model);
    }).catch(() => {
      if (!cancelled) setError('Il browser non riesce ad avviare WebGL. Attiva l’accelerazione grafica e ricarica.');
    });
    return () => {
      cancelled = true;
      renderRequest.current?.abort();
      viewer.current?.dispose();
      viewer.current = undefined;
    };
  }, [model]);
  useEffect(() => {
    if (!ready || !model || rendering) return;
    let cancelled = false;
    setGroomError('');
    void viewer.current?.setHair(profile, engine).then(() => {
      if (!cancelled) setDisplayed({ model, profile, engine });
    }).catch(() => {
      if (!cancelled) setGroomError('Impossibile preparare il taglio su questo dispositivo.');
    });
    return () => { cancelled = true; };
  }, [engine, model, profile, ready, rendering]);

  async function download() {
    const mounted = viewer.current;
    if (!mounted || renderRequest.current) return;
    const request = new AbortController();
    renderRequest.current = request;
    setRendering(true);
    setRenderStatus('Preparazione del rendering');
    try {
      const { blob, width, height } = await mounted.exportPortrait(setRenderStatus, request.signal);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `parted-${engine}-${angle ?? 'orbita'}-${width}x${height}.png`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setRenderStatus(`PNG salvato · ${width} × ${height}`);
    } catch {
      setRenderStatus(request.signal.aborted ? 'Rendering annullato.' : 'Il rendering non è riuscito.');
    } finally {
      renderRequest.current = undefined;
      setRendering(false);
    }
  }

  return <><div id="vista-3d" tabIndex={-1} className="stage app-frame" data-visual aria-label="Anteprima tridimensionale" aria-busy={busy || groomBusy}>
    <div className="stage-grid" aria-hidden="true" />
    <div className={`stage-poster${ready ? ' is-hidden' : ''}`} aria-hidden="true">
      <img src={`${import.meta.env.BASE_URL}parted/preview.webp`} width={308} height={520} alt="" />
    </div>
    <div className="visual-host" ref={host} data-hair-type={profile.type} data-fibre={profile.fibre ?? 'unset'} />
    <div className="stage-top">
      <span className="mono view-title"><Icon name="orbit" size={21} /> Vista 3D</span>
      <span className="mono view-state"><i />{!model || model.demo ? 'Modello demo' : 'Il tuo modello'}</span>
    </div>
    {(busy || groom || error || (!model && message)) && (
      <div className="stage-message" role="status">
        {(busy || groomBusy) && <span className="spinner" />}
        <span>{error || (busy ? message : groom || message)}</span>
        {!model && !busy && !error && <button type="button" onClick={onRetry}>Riprova</button>}
      </div>
    )}
    <div className="stage-bottom">
      <div className="view-toolbar" role="group" aria-label="Angolazione">
        {viewButtons.map(item => <button type="button" key={item.key} disabled={!ready || busy}
          aria-pressed={angle === item.key} onClick={() => {
            viewer.current?.view(item.key);
            setAngle(item.key);
          }}>{item.label}</button>)}
      </div>
      <div className="zoom-tools" role="group" aria-label="Zoom">
        <button type="button" aria-label="Riduci zoom" disabled={!ready || busy} onClick={() => viewer.current?.zoom(1.18)}><Icon name="minus" size={16} /></button>
        <button type="button" aria-label="Aumenta zoom" disabled={!ready || busy} onClick={() => viewer.current?.zoom(.85)}><Icon name="plus" size={16} /></button>
      </div>
    </div>
  </div>
  <div className="render-controls">
    <div className="engine-controls" role="group" aria-label="Motore capelli">
      <button type="button" aria-pressed={engine === 'fibres'} disabled={!ready || busy || rendering}
        onClick={() => { setEngine('fibres'); setRenderStatus(''); }}>Fibre 3D</button>
      <button type="button" aria-pressed={engine === 'legacy'} disabled={!ready || busy || rendering}
        onClick={() => { setEngine('legacy'); setRenderStatus(''); }}>Originale</button>
    </div>
    {rendering
      ? <button type="button" onClick={() => renderRequest.current?.abort()}>Annulla</button>
      : <button type="button" disabled={!hairReady || busy || !!error || !!groomError} onClick={() => void download()}>Scarica PNG HD</button>}
    <span className="render-status" role="status">{renderStatus}</span>
  </div></>;
}

function threePhotos(files: Partial<Photos>): files is Photos {
  return angles.every(angle => files[angle] !== undefined);
}

export function Studio() {
  const [files, setFiles] = useState<Partial<Photos>>({});
  const [demoInputs, setDemoInputs] = useState(false);
  const [style, setStyle] = useState(false);
  const [model, setModel] = useState<Model>();
  const [exampleKey, setExampleKey] = useState(0);
  const [preview, setPreview] = useState('Caricamento anteprima');
  const [previewBusy, setPreviewBusy] = useState(true);
  const [building, setBuilding] = useState(false);
  const [loadingPhotos, setLoadingPhotos] = useState(false);
  const [progress, setProgress] = useState('');
  const [notice, setNotice] = useState('');
  const [profile, setProfile] = useState<HairProfile>(demoHair);
  const personalRun = useRef(0);
  const interaction = building || loadingPhotos;
  const count = angles.filter(angle => files[angle]).length;

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setPreviewBusy(true);
      const run = personalRun.current;
      void Promise.all([demoPhotos(), import('./scene')]).then(async ([photos, { createHead }]) => {
        if (cancelled || run !== personalRun.current) return;
        const head = await createHead(photos, () => {});
        if (cancelled || run !== personalRun.current) {
          head.dispose();
          return;
        }
        setModel({ head, demo: true });
        setPreview('');
      }).catch(() => {
        if (!cancelled) setPreview('Anteprima demo non disponibile.');
      }).finally(() => {
        if (!cancelled) setPreviewBusy(false);
      });
    }, 20);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [exampleKey]);

  useEffect(() => () => model?.head.dispose(), [model]);

  function changeFile(angle: Angle, file: File) {
    const problem = photoIssue(file);
    if (problem) {
      setNotice(problem);
      return;
    }
    setFiles(previous => ({ ...previous, [angle]: file }));
    setDemoInputs(false);
    setNotice('');
  }

  async function loadExample() {
    setLoadingPhotos(true);
    setNotice('');
    try {
      setFiles(await demoPhotos());
      setDemoInputs(true);
      setStyle(true);
    } catch {
      setNotice('Le foto demo non sono disponibili. Riprova.');
    } finally {
      setLoadingPhotos(false);
    }
  }

  async function generate() {
    if (!threePhotos(files) || !style || interaction) return;
    personalRun.current++;
    setBuilding(true);
    setProgress('Preparazione delle foto');
    setNotice('');
    try {
      const { createHead } = await import('./scene');
      const head = await createHead(files, setProgress);
      setModel({ head, demo: demoInputs });
      if (window.matchMedia('(max-width: 760px)').matches) {
        window.requestAnimationFrame(() => document.getElementById('vista-3d')?.scrollIntoView({ block: 'start' }));
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Impossibile ricostruire la testa. Riprova con tre foto diverse.');
    } finally {
      setBuilding(false);
    }
  }

  return <>
    <a className="skip-link" href="#studio">Vai allo studio</a>
    <header className="site-header nav wrap">
      <a className="wordmark" href={import.meta.env.BASE_URL} aria-label="Parted, pagina iniziale">
        <span className="brand-mark" aria-hidden="true"><b /><b /></span>
        parted<span>.</span>
      </a>
      <div className="header-tools">
        <a href="#analisi-capelli">Analisi capelli</a>
        <span className="header-local mono"><Icon name="lock" size={16} /> Elaborazione locale</span>
      </div>
    </header>
    <main id="studio">
      <section className="hero studio" aria-label="Prova il tuo taglio" data-enter>
        <div className="studio-body wrap">
          <div className="editor">
            <div className="intro">
              <h1>Prova il<br />Middle Part<span>.</span></h1>
              <p>Tre foto per vedere come cade il taglio sul tuo viso, da ogni angolazione.</p>
            </div>
            <div className="step">
              <div className="step-title">
                <h2>Carica le foto</h2>
                <button type="button" className="text-button" disabled={interaction} onClick={() => void loadExample()}>
                  <Icon name="photo" size={15} /> Usa foto demo
                </button>
              </div>
              <div className="photo-slots">
                {angles.map(angle => <PhotoSlot key={angle} angle={angle} file={files[angle]} disabled={interaction} onChange={changeFile} />)}
              </div>
              <div className="photo-details">
                <span id="photo-hint">Testa intera, sfondo uniforme, luce simile.</span>
                <span className="mono" aria-live="polite">{count}/3</span>
              </div>
            </div>
            <div className="step cut-step">
              <div className="step-title">
                <h2>Scegli il taglio</h2>
                <a className="text-button" href="#analisi-capelli">Trova il tuo tipo <span aria-hidden="true">↓</span></a>
              </div>
              <button type="button" className={`cut-option${style ? ' selected' : ''}`} aria-pressed={style}
                onClick={() => setStyle(true)} disabled={interaction}>
                <span className="cut-mark" aria-hidden="true"><i /><i /></span>
                <span><strong>Middle Part con taper</strong><small>Tipo {profile.type}{profile.fibre ? ` · Fusto ${profile.fibre === 'spessa' ? 'spesso' : profile.fibre === 'media' ? 'medio' : 'fine'}` : ''}</small></span>
                <span className="cut-radio">{style && <Icon name="check" size={15} />}</span>
              </button>
            </div>
            <button type="button" className="generate" disabled={count !== 3 || !style || interaction} onClick={() => void generate()}>
              {building ? 'Sto creando il modello…' : 'Crea il modello 3D'}<Icon name="arrow" size={22} />
            </button>
            {notice && <p className="notice" role="alert">{notice}</p>}
          </div>
          <div className="preview">
            <Viewer model={model} profile={profile} busy={building || previewBusy} message={building ? progress : preview} onRetry={() => setExampleKey(key => key + 1)} />
            <div className="stage-help">
              <span><Icon name="orbit" size={16} /> Trascina per ruotare</span>
              <span>Le zone fuori inquadratura sono stimate.</span>
            </div>
          </div>
        </div>
      </section>
      <HairLab profile={profile} onProfile={setProfile} />
    </main>
  </>;
}
