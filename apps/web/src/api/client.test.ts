import { describe, expect, it, vi } from 'vitest';
import { ApiError, createApiClient, JobFailedError } from './client';
import type { Job } from './types';

const jsonRes = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const job = (status: Job['status'], extra: Partial<Job> = {}): Job => ({
  job_id: 'j1',
  kind: 'simulation',
  status,
  progress: status === 'succeeded' ? 1 : 0.3,
  stage: status,
  error: null,
  result: null,
  ...extra,
});

describe('api client', () => {
  it('builds URLs from baseUrl and parses JSON on success', async () => {
    const f = vi.fn().mockResolvedValue(jsonRes([{ study_id: 's1', created_at: 'x', n_sources: 1, n_layers: 2, status: 'ready' }]));
    const c = createApiClient({ baseUrl: 'http://x/api/v1/', fetch: f });
    const out = await c.listStudies();
    expect(out[0].study_id).toBe('s1');
    expect(f.mock.calls[0][0]).toBe('http://x/api/v1/studies');
  });

  it('turns {"detail": ...} into a typed ApiError', async () => {
    const f = vi.fn().mockResolvedValue(jsonRes({ detail: 'Study not found' }, 404));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const err = await c.getStudy('nope').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(404);
    expect((err as ApiError).message).toBe('Study not found');
  });

  it('formats FastAPI validation detail arrays', async () => {
    const f = vi.fn().mockResolvedValue(jsonRes({ detail: [{ loc: ['body', 'plan'], msg: 'field required' }] }, 422));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const err = (await c.getStudy('x').catch((e: unknown) => e)) as ApiError;
    expect(err.status).toBe(422);
    expect(err.message).toContain('body.plan: field required');
  });

  it('wraps network failures as ApiError status 0 but rethrows aborts', async () => {
    const c = createApiClient({ baseUrl: '/api/v1', fetch: vi.fn().mockRejectedValue(new TypeError('Failed to fetch')) });
    const err = (await c.health().catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
    const abort = new DOMException('Aborted', 'AbortError');
    const c2 = createApiClient({ baseUrl: '/api/v1', fetch: vi.fn().mockRejectedValue(abort) });
    await expect(c2.health()).rejects.toBe(abort);
  });

  it('passes the AbortSignal to fetch', async () => {
    const f = vi.fn().mockResolvedValue(jsonRes({ status: 'ok', engine_version: '0.1.0' }));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const ctrl = new AbortController();
    await c.health({ signal: ctrl.signal });
    expect((f.mock.calls[0][1] as RequestInit).signal).toBe(ctrl.signal);
  });

  it('delete resolves on 204 and createSimulation posts JSON', async () => {
    const f = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonRes({ simulation_id: 'sim', job_id: 'j' }, 202));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    await expect(c.deleteStudy('a b')).resolves.toBeUndefined();
    expect(f.mock.calls[0][0]).toBe('/api/v1/studies/a%20b');
    const plan = { plane_point_mm: [0, 0, 0], plane_normal: [0, 0, 1], translation_mm: [0, 0, 0], rotation_deg: [0, 0, 0], roi_radius_mm: 40 } as never;
    const r = await c.createSimulation('s', { procedure: 'genioplasty', plan, material_model: 'linear', ensemble_samples: 0, target_edge_mm: 4 });
    expect(r.job_id).toBe('j');
    const init = f.mock.calls[1][1] as RequestInit;
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body as string).material_model).toBe('linear');
  });

  it('uploads files as repeated multipart field "files" (fetch path)', async () => {
    const f = vi.fn().mockResolvedValue(jsonRes({ study_id: 's', job_id: 'j' }, 202));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    await c.createStudy([
      { file: new Blob(['a']), name: 'a.stl' },
      { file: new Blob(['b']), name: 'dir/b.stl' },
    ]);
    const body = (f.mock.calls[0][1] as RequestInit).body as FormData;
    expect(body.getAll('files')).toHaveLength(2);
    expect((body.getAll('files')[1] as File).name).toBe('dir/b.stl');
  });

  it('reports upload progress through XHR when requested', async () => {
    class FakeXhr {
      upload: { onprogress: ((e: ProgressEvent) => void) | null } = { onprogress: null };
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onabort: (() => void) | null = null;
      status = 202;
      statusText = 'Accepted';
      responseText = JSON.stringify({ study_id: 's', job_id: 'j' });
      open = vi.fn();
      setRequestHeader = vi.fn();
      abort = vi.fn();
      send = vi.fn(() => {
        this.upload.onprogress?.({ lengthComputable: true, loaded: 50, total: 100 } as ProgressEvent);
        this.onload?.();
      });
    }
    const c = createApiClient({ baseUrl: '/api/v1', xhrFactory: () => new FakeXhr() as unknown as XMLHttpRequest });
    const seen: number[] = [];
    const r = await c.createStudy([{ file: new Blob(['a']), name: 'a' }], { onProgress: (x) => seen.push(x) });
    expect(r.study_id).toBe('s');
    expect(seen).toEqual([0.5, 1]);
  });

  it('fetches meshes as ArrayBuffer', async () => {
    const f = vi.fn().mockResolvedValue(new Response(new Uint8Array([1, 2, 3]), { status: 200 }));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const buf = await c.getSimulationLayerMesh('s', 'sim', 'l');
    expect(buf.byteLength).toBe(3);
    expect(f.mock.calls[0][0]).toBe('/api/v1/studies/s/simulations/sim/layers/l/mesh');
  });
});

describe('pollJob', () => {
  const noSleep = () => Promise.resolve();

  it('polls until succeeded, reporting every update', async () => {
    const seq = [job('queued'), job('running'), job('running'), job('succeeded')];
    const f = vi.fn().mockImplementation(() => Promise.resolve(jsonRes(seq.shift())));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const updates: string[] = [];
    const out = await c.pollJob('j1', { sleep: noSleep, onUpdate: (j) => updates.push(j.status) });
    expect(out.status).toBe('succeeded');
    expect(updates).toEqual(['queued', 'running', 'running', 'succeeded']);
    expect(f).toHaveBeenCalledTimes(4);
  });

  it('resolves with a failed job; waitForJob throws JobFailedError with the message', async () => {
    const failed = job('failed', { error: 'solver did not converge' });
    const f = vi.fn().mockImplementation(() => Promise.resolve(jsonRes(failed)));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    expect((await c.pollJob('j1', { sleep: noSleep })).status).toBe('failed');
    const err = (await c.waitForJob('j1', { sleep: noSleep }).catch((e: unknown) => e)) as JobFailedError;
    expect(err).toBeInstanceOf(JobFailedError);
    expect(err.message).toBe('solver did not converge');
  });

  it('backs off geometrically up to the cap', async () => {
    const seq = [job('running'), job('running'), job('running'), job('running'), job('succeeded')];
    const f = vi.fn().mockImplementation(() => Promise.resolve(jsonRes(seq.shift())));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const delays: number[] = [];
    await c.pollJob('j1', {
      initialIntervalMs: 100,
      backoff: 2,
      maxIntervalMs: 300,
      sleep: (ms) => {
        delays.push(ms);
        return Promise.resolve();
      },
    });
    expect(delays).toEqual([100, 200, 300, 300]);
  });

  it('stops when aborted', async () => {
    const f = vi.fn().mockImplementation(() => Promise.resolve(jsonRes(job('running'))));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    const ctrl = new AbortController();
    const p = c.pollJob('j1', {
      signal: ctrl.signal,
      sleep: () => {
        ctrl.abort();
        return Promise.resolve();
      },
    });
    await expect(p).rejects.toMatchObject({ name: 'AbortError' });
  });

  it('propagates HTTP errors from the job endpoint', async () => {
    const f = vi.fn().mockResolvedValue(jsonRes({ detail: 'Job not found' }, 404));
    const c = createApiClient({ baseUrl: '/api/v1', fetch: f });
    await expect(c.pollJob('zzz', { sleep: noSleep })).rejects.toMatchObject({ status: 404, message: 'Job not found' });
  });
});
