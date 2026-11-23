import { useCallback, useEffect, useRef, useState, type DragEvent } from 'react';
import { api, ApiError, isAbortError, JobFailedError } from '../api/client';
import type { StudyListItem } from '../api/types';
import { collectDroppedFiles, fromFileList, type PickedFile } from '../core/files';
import { fmtDate, formatBytes } from '../core/format';
import { describeError, openStudy } from '../store/actions';
import { AtlasPreview } from './AtlasPreview';
import './intake.css';

type Phase = 'idle' | 'uploading' | 'processing' | 'failed';

const chapters = [
  {
    title: 'DICOM and mesh support',
    text: 'Import a scan or mesh. The study records where each anatomical layer came from.',
    image: 'workspace',
    alt: 'Anatomical workspace with the synthetic head and layer controls',
  },
  {
    title: '3D anatomical layers',
    text: 'Toggle structures, adjust opacity and move a clipping plane through the 3D model.',
    image: 'section',
    alt: 'Cross-section of the synthetic head with individual layers visible',
  },
  {
    title: 'Simulation comparison',
    text: 'Compare the original model with an estimated result and inspect its uncertainty.',
    image: 'comparison',
    alt: 'Before and after view of a simulation on the synthetic phantom',
  },
];

export function Intake({ onRequestAccess, connectionVersion = 0 }: { onRequestAccess?: () => void; connectionVersion?: number }) {
  const [files, setFiles] = useState<PickedFile[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [phase, setPhase] = useState<Phase>('idle');
  const [uploadFrac, setUploadFrac] = useState(0);
  const [job, setJob] = useState<{ progress: number; stage: string; status: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const importCard = useRef<HTMLElement>(null);

  const [studies, setStudies] = useState<StudyListItem[] | null>(null);
  const [studiesError, setStudiesError] = useState<{ message: string; locked: boolean } | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [openError, setOpenError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setStudiesError(null);
    try {
      setStudies(await api.listStudies({ signal }));
    } catch (e) {
      if (isAbortError(e)) return;
      setStudiesError({ message: describeError(e), locked: e instanceof ApiError && e.status === 401 });
      setStudies([]);
    }
  }, []);

  useEffect(() => {
    const c = new AbortController();
    if (!abortRef.current) {
      setError(null);
      setPhase('idle');
    }
    void refresh(c.signal);
    return () => c.abort();
  }, [connectionVersion, refresh]);

  useEffect(() => () => abortRef.current?.abort(), []);

  // folder input needs a non-standard attribute
  useEffect(() => {
    folderInput.current?.setAttribute('webkitdirectory', '');
    folderInput.current?.setAttribute('directory', '');
  }, []);

  const addFiles = (picked: PickedFile[]) => {
    if (picked.length === 0 || abortRef.current) return;
    setFiles((cur) => {
      const seen = new Set(cur.map((p) => p.path + ':' + p.file.size));
      const added = picked.filter((p) => {
        const key = p.path + ':' + p.file.size;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
      return [...cur, ...added];
    });
    setError(null);
    importCard.current?.focus({ preventScroll: true });
    importCard.current?.scrollIntoView?.({ block: 'start' });
  };

  const onDrop = async (e: DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (abortRef.current) return;
    try {
      addFiles(await collectDroppedFiles(e.dataTransfer));
    } catch (err) {
      setError(describeError(err));
    }
  };

  const busy = phase === 'uploading' || phase === 'processing';
  const total = files.reduce((a, f) => a + f.file.size, 0);

  const upload = async () => {
    if (files.length === 0 || abortRef.current) return;
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setError(null);
    setPhase('uploading');
    setUploadFrac(0);
    setJob(null);
    try {
      const created = await api.createStudy(
        files.map((f) => ({ file: f.file, name: f.path })),
        { signal: ctrl.signal, onProgress: setUploadFrac },
      );
      setPhase('processing');
      setJob({ progress: 0, stage: 'Queued', status: 'queued' });
      await api.waitForJob(created.job_id, {
        signal: ctrl.signal,
        onUpdate: (j) => setJob({ progress: j.progress, stage: j.stage, status: j.status }),
      });
      await openStudy(created.study_id, ctrl.signal);
    } catch (e) {
      if (isAbortError(e)) {
        setPhase('idle');
        return;
      }
      setPhase('failed');
      setError(e instanceof JobFailedError ? `Ingestion ${e.job.status}: ${e.message}` : describeError(e));
      void refresh();
    } finally {
      abortRef.current = null;
    }
  };

  const cancel = () => abortRef.current?.abort();

  const open = async (id: string) => {
    setBusyId(id);
    setOpenError(null);
    try {
      await openStudy(id);
    } catch (e) {
      setOpenError(`Could not open study ${id.slice(0, 8)}: ${describeError(e)}`);
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (id: string) => {
    setBusyId(id);
    setOpenError(null);
    try {
      await api.deleteStudy(id);
      setConfirmDelete(null);
      await refresh();
    } catch (e) {
      setOpenError(`Delete failed: ${describeError(e)}`);
    } finally {
      setBusyId(null);
    }
  };

  const pct = Math.round((phase === 'uploading' ? uploadFrac : (job?.progress ?? 0)) * 100);

  return (
    <>
    <main className="intake-home" id="main" tabIndex={-1}>
      <section className="hero hero--product intake-hero" data-enter="" aria-labelledby="intake-title">
        <div className="wrap site-wrap">
          <div className="hero-text intake-hero-stack">
          <div className="hero__grid intake-hero-head">
            <div className="hero__text">
              <p className="intake-kicker"><span aria-hidden="true" /> Craniofacial research</p>
              <h1 id="intake-title">Facial digital twins</h1>
            </div>
            <div className="intake-hero-aside">
              <p className="hero__lead">
                Explore a synthetic facial twin in 3D. Import DICOM, NIfTI or meshes to inspect the layers in your own study.
              </p>
              <div className="btn-row intake-hero-actions">
                <button
                  type="button"
                  className="btn btn--primary intake-button"
                  onClick={() => fileInput.current?.click()}
                  disabled={busy}
                >
                  <span aria-hidden="true">+</span>
                  Choose files
                </button>
                <a className="btn btn--secondary intake-button" href="#studies">Open library <span aria-hidden="true">↘</span></a>
              </div>
            </div>
          </div>
          <AtlasPreview />
          </div>
        </div>
      </section>

      <section className="section intake-method" id="workflow" data-moment="pinned-chapters" aria-labelledby="workflow-title" tabIndex={-1}>
        <div className="wrap site-wrap mo-pc__grid">
          <div className="mo-pc__text">
            <h2 id="workflow-title">Facial twin workflow</h2>
            <ol className="mo-pc__steps">
              {chapters.map(({ title, text, image, alt }) => (
                <li key={image} className="mo-pc__step">
                  <h3>{title}</h3>
                  <p>{text}</p>
                  <figure className="mo-pc__visual app-frame">
                    <img
                      src={`/specimen/workflow-${image}.webp`}
                      srcSet={`/specimen/workflow-${image}-640.webp 640w, /specimen/workflow-${image}.webp 1120w`}
                      sizes="(max-width: 639px) calc(100vw - 64px), (max-width: 1023px) 45vw, 628px"
                      width={1120}
                      height={700}
                      alt={alt}
                      loading="lazy"
                    />
                  </figure>
                </li>
              ))}
            </ol>
          </div>
          <div className="mo-pc__visuals frame" />
        </div>
      </section>

      <section className="section intake-library" id="studies" aria-labelledby="studies-title" tabIndex={-1}>
        <div className="wrap site-wrap">
          <div className="intake-library-head">
            <h2 id="studies-title">Digital twin studies</h2>
            <p>Import a dataset or reopen a study to continue your work.</p>
          </div>

          <div className="intake-library-grid app-frame" data-ui="study-library">
            <article className="intake-card" id="new-study" aria-labelledby="new-study-title" tabIndex={-1} ref={importCard}>
              <h3 id="new-study-title">New study</h3>
              <p className="intake-card-description">
                Import DICOM folders, ZIP archives, NIfTI, NRRD, MetaImage, 3D meshes or JSON sidecars.
              </p>
              <input
                ref={fileInput}
                type="file"
                multiple
                hidden
                data-testid="file-input"
                aria-label="Choose files"
                onChange={(e) => {
                  addFiles(fromFileList(e.target.files));
                  e.target.value = '';
                }}
              />
              <input
                ref={folderInput}
                type="file"
                multiple
                hidden
                data-testid="folder-input"
                aria-label="Choose a folder"
                onChange={(e) => {
                  addFiles(fromFileList(e.target.files));
                  e.target.value = '';
                }}
              />
              <button
                className={`intake-dropzone${dragOver ? ' over' : ''}`}
                type="button"
                data-testid="dropzone"
                disabled={busy}
                onClick={() => fileInput.current?.click()}
                onDragOver={(e) => {
                  e.preventDefault();
                  if (!busy) setDragOver(true);
                }}
                onDragLeave={(e) => {
                  if (!(e.relatedTarget instanceof Node) || !e.currentTarget.contains(e.relatedTarget)) {
                    setDragOver(false);
                  }
                }}
                onDrop={(e) => void onDrop(e)}
              >
                <span className="intake-dropzone-icon" aria-hidden="true">↑</span>
                <span className="intake-dropzone-title">Drag and drop files or folders</span>
                <span className="intake-dropzone-hint">or choose files</span>
              </button>
              <button
                type="button"
                className="btn btn--secondary intake-button intake-folder-button"
                data-testid="folder-button"
                onClick={() => folderInput.current?.click()}
                disabled={busy}
              >
                Browse folder
              </button>

              <div className="intake-queue-head">
                <p className="intake-file-summary" aria-live="polite" data-testid={files.length === 0 ? 'file-list-empty' : 'file-summary'}>
                  {files.length === 0 ? 'No files selected.' : `${files.length} file${files.length === 1 ? '' : 's'} · ${formatBytes(total)}`}
                </p>
                {files.length > 0 && !busy && (
                  <button type="button" className="btn btn--secondary intake-button" onClick={() => setFiles([])}>Clear files</button>
                )}
              </div>
              <div className="intake-actions">
                <button type="button" className="btn btn--primary intake-button" data-testid="upload-button" onClick={() => void upload()} disabled={files.length === 0 || busy}>
                  {phase === 'uploading' ? 'Uploading…' : phase === 'processing' ? 'Processing…' : 'Upload & ingest'}
                </button>
                {busy && (
                  <button type="button" className="btn btn--secondary intake-button" onClick={cancel}>Cancel</button>
                )}
              </div>

              {(busy || phase === 'failed') && (
                <div className="job-box" data-testid="job-box">
                  <div className="job-line">
                    <span data-testid="job-stage" role="status">
                      {phase === 'uploading' ? 'Uploading files…' : phase === 'failed' ? 'Ingestion failed' : (job?.stage || 'Working…')}
                    </span>
                    <span>{phase === 'failed' ? '' : `${pct}%`}</span>
                  </div>
                  <div
                    className="progress"
                    role="progressbar"
                    aria-label={phase === 'uploading' ? 'Upload progress' : 'Ingestion progress'}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={pct}
                    data-testid="job-progress"
                  >
                    <div className={`progress-fill${phase === 'failed' ? ' failed' : ''}`} style={{ width: `${pct}%` }} />
                  </div>
                </div>
              )}
              {error && (
                <div className="alert error intake-alert" role="alert" data-testid="job-error">{error}</div>
              )}

              {files.length > 0 && (
                <ul className="intake-file-list" data-testid="file-list" aria-label="Selected files">
                  {files.map((f, i) => (
                    <li key={f.path + ':' + f.file.size} data-testid="file-item">
                      <span className="intake-file-name" title={f.path}>{f.path}</span>
                      <span className="intake-file-size">{formatBytes(f.file.size)}</span>
                      <button
                        type="button"
                        className="intake-remove-file"
                        aria-label={`Remove ${f.path}`}
                        disabled={busy}
                        onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))}
                      >
                        ×
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </article>

            <article className="intake-card intake-saved" aria-labelledby="saved-studies-title">
              <div className="intake-card-head">
                <h3 id="saved-studies-title">Saved studies</h3>
                <button type="button" className="btn btn--secondary intake-button" onClick={() => void refresh()}>
                  Refresh
                </button>
              </div>
              {openError && <div className="alert error intake-alert" role="alert">{openError}</div>}
              {studies === null && <p className="intake-note" role="status">Loading studies…</p>}
              {studiesError && (studiesError.locked ? (
                <div className="intake-note intake-locked" data-testid="studies-error">
                  <p role="status">Add your API token in API access to see saved studies.</p>
                  {onRequestAccess && (
                    <button type="button" className="btn btn--secondary intake-button" onClick={onRequestAccess}>Open API access</button>
                  )}
                </div>
              ) : (
                <div className="alert error intake-alert" role="alert" data-testid="studies-error">
                  Could not load studies. {studiesError.message}
                </div>
              ))}
              {studies !== null && !studiesError && studies.length === 0 && (
                <p className="intake-note">No studies yet. Upload files to create one.</p>
              )}
              <ul className="intake-study-list" data-testid="study-list" aria-label="Saved studies">
                {(studies ?? []).map((s) => (
                  <li key={s.study_id} data-testid={`study-row-${s.study_id}`}>
                    <div className="intake-study-info">
                      <code title={s.study_id}>{s.study_id.slice(0, 8)}</code>
                      <time dateTime={s.created_at}>{fmtDate(s.created_at)}</time>
                      <span>{s.n_sources} sources · {s.n_layers} layers · {s.status}</span>
                    </div>
                    <div className="intake-actions">
                      <button
                        type="button"
                        className="btn btn--secondary intake-button"
                        data-testid={`study-open-${s.study_id}`}
                        data-study-id={s.study_id}
                        disabled={busyId !== null}
                        onClick={() => void open(s.study_id)}
                      >
                        Open
                      </button>
                      {confirmDelete === s.study_id ? (
                        <>
                          <button
                            type="button"
                            className="btn btn--secondary intake-button intake-danger-button"
                            data-testid={`study-delete-confirm-${s.study_id}`}
                            disabled={busyId !== null}
                            onClick={() => void remove(s.study_id)}
                          >
                            Confirm delete
                          </button>
                          <button type="button" className="btn btn--secondary intake-button" disabled={busyId !== null} onClick={() => setConfirmDelete(null)}>
                            Cancel
                          </button>
                        </>
                      ) : (
                        <button
                          type="button"
                          className="btn btn--secondary intake-button"
                          data-testid={`study-delete-${s.study_id}`}
                          aria-label={`Delete study ${s.study_id.slice(0, 8)}`}
                          disabled={busyId !== null}
                          onClick={() => setConfirmDelete(s.study_id)}
                        >
                          Delete
                        </button>
                      )}
                    </div>
                    {confirmDelete === s.study_id && (
                      <p className="intake-delete-warning" role="status">Permanently deletes the study and all derived artifacts.</p>
                    )}
                  </li>
                ))}
              </ul>
            </article>
          </div>
        </div>
      </section>
    </main>
      <footer className="footer closing footer--dark intake-footer">
        <div className="wrap site-wrap">
          <div className="closing__cta close--type">
            <h2>Bring in a new scan</h2>
            <button type="button" className="btn btn--primary btn--xl btn--wide intake-button" data-visual="" disabled={busy}
              onClick={() => fileInput.current?.click()}>
              Choose files
            </button>
          </div>
          <div className="closing__links">
            <nav className="intake-footer-nav" aria-label="Footer">
              <div>
                <h3>Workspace</h3>
                <a href="#main">Anatomy</a>
                <a href="#workflow">Workflow</a>
                <a href="#studies">Studies</a>
              </div>
              <div>
                <h3>Resources</h3>
                <a href="/api/docs">API documentation ↗</a>
              </div>
            </nav>
            <div className="intake-footer-end">
              <strong>Anatomic Visibility</strong>
              <p>Research prototype. Tested on synthetic data only. Not for clinical use.</p>
            </div>
          </div>
        </div>
      </footer>
    </>
  );
}
