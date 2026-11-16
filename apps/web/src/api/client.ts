import type {
  CreateSimulationResponse,
  CreateRegistrationResponse,
  RegistrationRequest,
  CreateStudyResponse,
  GenioplastyDefaults,
  HealthResponse,
  Job,
  SimulationRequest,
  SimulationSummary,
  StudyListItem,
  StudyManifest,
} from './types';
import { TERMINAL_JOB_STATUSES } from './types';

// Kept only in memory; never exported with sessions or stored in localStorage.
let apiToken = '';
export function setApiToken(token: string): void { apiToken = token.trim(); }

export const DEFAULT_API_BASE = '/api/v1';

/** Error built from the contract's `{"detail": ...}` body (or a transport failure with status 0). */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export class JobFailedError extends Error {
  readonly job: Job;
  constructor(job: Job) {
    super(job.error ?? `Job ${job.job_id} ${job.status}`);
    this.name = 'JobFailedError';
    this.job = job;
  }
}

export function isAbortError(e: unknown): boolean {
  return (
    typeof e === 'object' &&
    e !== null &&
    'name' in e &&
    (e as { name?: unknown }).name === 'AbortError'
  );
}

/** FastAPI "detail" is either a string or a list of {loc,msg} validation errors. */
export function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      if (typeof d === 'string') return d;
      if (d && typeof d === 'object' && 'msg' in d) {
        const loc = Array.isArray((d as { loc?: unknown[] }).loc)
          ? ((d as { loc: unknown[] }).loc.join('.') + ': ')
          : '';
        return loc + String((d as { msg: unknown }).msg);
      }
      return JSON.stringify(d);
    });
    if (parts.length) return parts.join('; ');
  }
  if (detail && typeof detail === 'object') return JSON.stringify(detail);
  return fallback;
}

export interface RequestOptions {
  signal?: AbortSignal;
}

export interface ClientOptions {
  token?: () => string;
  baseUrl?: string;
  fetch?: typeof fetch;
  /** Injectable for tests; defaults to window.XMLHttpRequest (used only for upload progress). */
  xhrFactory?: () => XMLHttpRequest;
}

export interface UploadItem {
  file: Blob;
  /** Name sent in the multipart part (relative path for folder uploads). */
  name: string;
}

export interface UploadOptions extends RequestOptions {
  onProgress?: (fraction: number) => void;
}

export interface PollOptions extends RequestOptions {
  initialIntervalMs?: number;
  maxIntervalMs?: number;
  backoff?: number;
  onUpdate?: (job: Job) => void;
  /** Injectable for tests. */
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
}

export function defaultSleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException('Aborted', 'AbortError'));
      return;
    }
    const t = setTimeout(() => {
      signal?.removeEventListener('abort', onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(t);
      reject(new DOMException('Aborted', 'AbortError'));
    };
    signal?.addEventListener('abort', onAbort, { once: true });
  });
}

export function createApiClient(options: ClientOptions = {}) {
  const baseUrl = (options.baseUrl ?? import.meta.env.VITE_API_BASE ?? DEFAULT_API_BASE).replace(
    /\/+$/,
    '',
  );
  const doFetch: typeof fetch = (input, init) => (options.fetch ?? globalThis.fetch)(input, init);

  const url = (path: string) => `${baseUrl}${path}`;
  const enc = encodeURIComponent;
  const token = () => options.token ? options.token() : apiToken;

  async function toError(res: Response): Promise<ApiError> {
    let detail: unknown;
    let text = '';
    try {
      text = await res.text();
      detail = text ? (JSON.parse(text) as { detail?: unknown }).detail : undefined;
    } catch {
      detail = undefined;
    }
    const fallback = text && detail === undefined ? text.slice(0, 300) : res.statusText || `HTTP ${res.status}`;
    return new ApiError(res.status, detailToMessage(detail, fallback), detail);
  }

  async function send(path: string, init: RequestInit): Promise<Response> {
    let res: Response;
    try {
      const headers = new Headers(init.headers);
      if (token()) headers.set('Authorization', `Bearer ${token()}`);
      res = await doFetch(url(path), { ...init, headers });
    } catch (e) {
      if (isAbortError(e)) throw e;
      throw new ApiError(0, `Network error: ${e instanceof Error ? e.message : String(e)}`);
    }
    if (!res.ok) throw await toError(res);
    return res;
  }

  async function json<T>(path: string, init: RequestInit = {}): Promise<T> {
    const res = await send(path, { ...init, headers: { Accept: 'application/json', ...(init.headers ?? {}) } });
    return (await res.json()) as T;
  }

  function uploadViaXhr(form: FormData, opts: UploadOptions): Promise<CreateStudyResponse> {
    return new Promise((resolve, reject) => {
      const xhr = options.xhrFactory ? options.xhrFactory() : new XMLHttpRequest();
      xhr.open('POST', url('/studies'));
      xhr.setRequestHeader('Accept', 'application/json');
      if (token()) xhr.setRequestHeader('Authorization', `Bearer ${token()}`);
      xhr.upload.onprogress = (ev: ProgressEvent) => {
        if (ev.lengthComputable && ev.total > 0) opts.onProgress?.(ev.loaded / ev.total);
      };
      xhr.onload = () => {
        let body: unknown;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          body = undefined;
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          opts.onProgress?.(1);
          resolve(body as CreateStudyResponse);
        } else {
          const detail = (body as { detail?: unknown } | undefined)?.detail;
          reject(new ApiError(xhr.status, detailToMessage(detail, xhr.statusText || `HTTP ${xhr.status}`), detail));
        }
      };
      xhr.onerror = () => reject(new ApiError(0, 'Network error during upload'));
      xhr.onabort = () => reject(new DOMException('Aborted', 'AbortError'));
      if (opts.signal) {
        if (opts.signal.aborted) {
          reject(new DOMException('Aborted', 'AbortError'));
          return;
        }
        opts.signal.addEventListener('abort', () => xhr.abort(), { once: true });
      }
      xhr.send(form);
    });
  }

  const client = {
    baseUrl,
    health: (o: RequestOptions = {}) => json<HealthResponse>('/health', { signal: o.signal }),

    listStudies: (o: RequestOptions = {}) => json<StudyListItem[]>('/studies', { signal: o.signal }),

    /** Multipart upload, field `files` repeated. XHR is used only when progress is requested (fetch has no upload progress). */
    createStudy(items: UploadItem[], o: UploadOptions = {}): Promise<CreateStudyResponse> {
      const form = new FormData();
      for (const it of items) form.append('files', it.file, it.name);
      if (o.onProgress && (options.xhrFactory || typeof XMLHttpRequest !== 'undefined')) {
        return uploadViaXhr(form, o);
      }
      return json<CreateStudyResponse>('/studies', { method: 'POST', body: form, signal: o.signal });
    },

    getStudy: (id: string, o: RequestOptions = {}) =>
      json<StudyManifest>(`/studies/${enc(id)}`, { signal: o.signal }),

    async deleteStudy(id: string, o: RequestOptions = {}): Promise<void> {
      await send(`/studies/${enc(id)}`, { method: 'DELETE', signal: o.signal });
    },

    getJob: (id: string, o: RequestOptions = {}) => json<Job>(`/jobs/${enc(id)}`, { signal: o.signal }),

    cancelJob: (id: string, o: RequestOptions = {}) =>
      json<Job>(`/jobs/${enc(id)}/cancel`, { method: 'POST', signal: o.signal }),

    async getLayerMesh(studyId: string, layerId: string, o: RequestOptions = {}): Promise<ArrayBuffer> {
      const res = await send(`/studies/${enc(studyId)}/layers/${enc(layerId)}/mesh`, {
        headers: { Accept: 'model/gltf-binary' },
        signal: o.signal,
      });
      return res.arrayBuffer();
    },

    getGenioplastyDefaults: (studyId: string, o: RequestOptions = {}) =>
      json<GenioplastyDefaults>(`/studies/${enc(studyId)}/procedures/genioplasty/defaults`, {
        signal: o.signal,
      }),

    createSimulation: (studyId: string, body: SimulationRequest, o: RequestOptions = {}) =>
      json<CreateSimulationResponse>(`/studies/${enc(studyId)}/simulations`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: o.signal,
      }),

    createRegistration: (studyId: string, body: RegistrationRequest, o: RequestOptions = {}) =>
      json<CreateRegistrationResponse>(`/studies/${enc(studyId)}/registrations`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body), signal: o.signal,
      }),

    getSimulation: (studyId: string, simulationId: string, o: RequestOptions = {}) =>
      json<SimulationSummary>(`/studies/${enc(studyId)}/simulations/${enc(simulationId)}`, {
        signal: o.signal,
      }),

    async getSimulationLayerMesh(
      studyId: string,
      simulationId: string,
      layerId: string,
      o: RequestOptions = {},
    ): Promise<ArrayBuffer> {
      const res = await send(
        `/studies/${enc(studyId)}/simulations/${enc(simulationId)}/layers/${enc(layerId)}/mesh`,
        { headers: { Accept: 'model/gltf-binary' }, signal: o.signal },
      );
      return res.arrayBuffer();
    },

    /**
     * Poll a job until it reaches a terminal state (succeeded | failed | cancelled) and
     * resolve with it. Backoff grows geometrically up to maxIntervalMs. Abort via `signal`.
     */
    async pollJob(jobId: string, p: PollOptions = {}): Promise<Job> {
      const sleep = p.sleep ?? defaultSleep;
      const backoff = p.backoff ?? 1.5;
      const maxInterval = p.maxIntervalMs ?? 3000;
      let interval = p.initialIntervalMs ?? 400;
      for (;;) {
        if (p.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
        const job = await client.getJob(jobId, { signal: p.signal });
        p.onUpdate?.(job);
        if (TERMINAL_JOB_STATUSES.includes(job.status)) return job;
        await sleep(interval, p.signal);
        interval = Math.min(maxInterval, Math.round(interval * backoff));
      }
    },

    /** Like pollJob but throws JobFailedError unless the job succeeded. */
    async waitForJob(jobId: string, p: PollOptions = {}): Promise<Job> {
      const job = await client.pollJob(jobId, p);
      if (job.status !== 'succeeded') throw new JobFailedError(job);
      return job;
    },
  };
  return client;
}

export type ApiClient = ReturnType<typeof createApiClient>;

export const api: ApiClient = createApiClient();
