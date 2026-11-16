import { useCallback, useEffect, useRef, useState, type DragEvent, type KeyboardEvent } from 'react';
import { api, isAbortError, JobFailedError } from '../api/client';
import type { StudyListItem } from '../api/types';
import { collectDroppedFiles, fromFileList, type PickedFile } from '../core/files';
import { fmtDate, formatBytes } from '../core/format';
import { describeError, openStudy } from '../store/actions';

type Phase = 'idle' | 'uploading' | 'processing' | 'failed';

export function Intake() {
  const [files, setFiles] = useState<PickedFile[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [phase, setPhase] = useState<Phase>('idle');
  const [uploadFrac, setUploadFrac] = useState(0);
  const [job, setJob] = useState<{ progress: number; stage: string; status: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);

  const [studies, setStudies] = useState<StudyListItem[] | null>(null);
  const [studiesError, setStudiesError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [openError, setOpenError] = useState<string | null>(null);

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setStudiesError(null);
    try {
      setStudies(await api.listStudies({ signal }));
    } catch (e) {
      if (isAbortError(e)) return;
      setStudiesError(describeError(e));
      setStudies([]);
    }
  }, []);

  useEffect(() => {
    const c = new AbortController();
    void refresh(c.signal);
    return () => c.abort();
  }, [refresh]);

  useEffect(() => () => abortRef.current?.abort(), []);

  // folder input needs a non-standard attribute
  useEffect(() => {
    folderInput.current?.setAttribute('webkitdirectory', '');
    folderInput.current?.setAttribute('directory', '');
  }, []);

  const addFiles = (picked: PickedFile[]) => {
    setFiles((cur) => {
      const seen = new Set(cur.map((p) => p.path + ':' + p.file.size));
      return [...cur, ...picked.filter((p) => !seen.has(p.path + ':' + p.file.size))];
    });
    setError(null);
  };

  const onDrop = async (e: DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    try {
      addFiles(await collectDroppedFiles(e.dataTransfer));
    } catch (err) {
      setError(describeError(err));
    }
  };

  const busy = phase === 'uploading' || phase === 'processing';
  const total = files.reduce((a, f) => a + f.file.size, 0);

  const upload = async () => {
    if (files.length === 0 || busy) return;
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

  const onZoneKey = (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      fileInput.current?.click();
    }
  };

  const pct = Math.round((phase === 'uploading' ? uploadFrac : (job?.progress ?? 0)) * 100);

  return (
    <div className="page intake">
      <section className="panel intake-main">
        <h1>New study</h1>
        <p className="muted">
          Upload imaging volumes (DICOM, NIfTI, NRRD, MetaImage), meshes (STL, OBJ, PLY, glTF, VTK) and optional sidecar JSON. Folders are
          supported — DICOM series are grouped on the server.
        </p>
        <div
          className={`dropzone${dragOver ? ' over' : ''}`}
          role="button"
          tabIndex={0}
          aria-label="Drop files or folders here, or press Enter to choose files"
          data-testid="dropzone"
          onClick={() => fileInput.current?.click()}
          onKeyDown={onZoneKey}
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => void onDrop(e)}
        >
          <div className="dz-title">Drag &amp; drop files or folders</div>
          <div className="muted">or click to browse</div>
        </div>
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
        <div className="row">
          <button type="button" className="btn" onClick={() => fileInput.current?.click()} disabled={busy}>
            Choose files…
          </button>
          <button type="button" className="btn" data-testid="folder-button" onClick={() => folderInput.current?.click()} disabled={busy}>
            Choose folder…
          </button>
          <span className="spacer" />
          {files.length > 0 && !busy && (
            <button type="button" className="btn ghost" onClick={() => setFiles([])}>
              Clear
            </button>
          )}
        </div>

        {files.length === 0 ? (
          <p className="empty" data-testid="file-list-empty">
            No files selected.
          </p>
        ) : (
          <>
            <div className="muted small" data-testid="file-summary">
              {files.length} file{files.length === 1 ? '' : 's'} · {formatBytes(total)}
            </div>
            <ul className="file-list" data-testid="file-list">
              {files.map((f, i) => (
                <li key={f.path + i} data-testid="file-item">
                  <span className="file-name" title={f.path}>
                    {f.path}
                  </span>
                  <span className="muted">{formatBytes(f.file.size)}</span>
                  <button
                    type="button"
                    className="icon-btn"
                    aria-label={`Remove ${f.path}`}
                    disabled={busy}
                    onClick={() => setFiles((cur) => cur.filter((_, j) => j !== i))}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}

        <div className="row">
          <button type="button" className="btn primary" data-testid="upload-button" onClick={() => void upload()} disabled={files.length === 0 || busy}>
            {phase === 'uploading' ? 'Uploading…' : phase === 'processing' ? 'Processing…' : 'Upload & ingest'}
          </button>
          {busy && (
            <button type="button" className="btn" onClick={cancel}>
              Cancel
            </button>
          )}
        </div>

        {(busy || phase === 'failed') && (
          <div className="job-box" data-testid="job-box">
            <div className="job-line">
              <span data-testid="job-stage">
                {phase === 'uploading' ? 'Uploading files…' : (job?.stage || 'Working…')}
              </span>
              <span className="muted">{phase === 'failed' ? '' : `${pct}%`}</span>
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
          <div className="alert error" role="alert" data-testid="job-error">
            {error}
          </div>
        )}
      </section>

      <section className="panel intake-list">
        <div className="row">
          <h2>Studies</h2>
          <span className="spacer" />
          <button type="button" className="btn ghost" onClick={() => void refresh()}>
            Refresh
          </button>
        </div>
        {openError && (
          <div className="alert error" role="alert">
            {openError}
          </div>
        )}
        {studies === null && <p className="muted">Loading studies…</p>}
        {studiesError && (
          <div className="alert error" role="alert" data-testid="studies-error">
            Could not load studies: {studiesError}
          </div>
        )}
        {studies !== null && !studiesError && studies.length === 0 && <p className="empty">No studies yet. Upload files to create one.</p>}
        <ul className="study-list" data-testid="study-list">
          {(studies ?? []).map((s) => (
            <li key={s.study_id} data-testid={`study-row-${s.study_id}`}>
              <div className="study-info">
                <code title={s.study_id}>{s.study_id.slice(0, 8)}</code>
                <span className="muted small">{fmtDate(s.created_at)}</span>
                <span className="small">
                  {s.n_sources} sources · {s.n_layers} layers · <em>{s.status}</em>
                </span>
              </div>
              <div className="row">
                <button
                  type="button"
                  className="btn"
                  data-testid={`study-open-${s.study_id}`}
                  data-study-id={s.study_id}
                  disabled={busyId === s.study_id}
                  onClick={() => void open(s.study_id)}
                >
                  Open
                </button>
                {confirmDelete === s.study_id ? (
                  <>
                    <button
                      type="button"
                      className="btn danger"
                      data-testid={`study-delete-confirm-${s.study_id}`}
                      disabled={busyId === s.study_id}
                      onClick={() => void remove(s.study_id)}
                    >
                      Confirm delete
                    </button>
                    <button type="button" className="btn ghost" onClick={() => setConfirmDelete(null)}>
                      Cancel
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="btn ghost"
                    data-testid={`study-delete-${s.study_id}`}
                    aria-label={`Delete study ${s.study_id.slice(0, 8)}`}
                    onClick={() => setConfirmDelete(s.study_id)}
                  >
                    Delete
                  </button>
                )}
              </div>
              {confirmDelete === s.study_id && <div className="small warn-text">Permanently deletes the study and all derived artifacts.</div>}
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
