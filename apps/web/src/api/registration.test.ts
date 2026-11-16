import { afterEach, describe, expect, it, vi } from 'vitest';
import { createApiClient, setApiToken } from './client';

const json = (data: unknown) => new Response(JSON.stringify(data), {status: 200});

afterEach(() => setApiToken(''));

describe('registration and bearer access', () => {
  it('posts registration requests with a bearer header', async () => {
    const fetch = vi.fn().mockResolvedValue(json({derived_study_id: 'child', job_id: 'j'}));
    const client = createApiClient({fetch, token: () => 'test-access'});
    const body = {method: 'landmarks' as const, fixed_source_id: 'f', moving_source_id: 'm'};
    expect(await client.createRegistration('parent', body)).toEqual({derived_study_id: 'child', job_id: 'j'});
    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe('/api/v1/studies/parent/registrations');
    expect(init.method).toBe('POST');
    expect(new Headers(init.headers).get('Authorization')).toBe('Bearer test-access');
    expect(JSON.parse(init.body)).toEqual(body);
  });

  it('sets and clears the in-memory token for existing client instances', async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(json([])));
    const client = createApiClient({fetch});
    setApiToken(' test-access ');
    await client.listStudies();
    expect(new Headers(fetch.mock.calls[0][1].headers).get('Authorization')).toBe('Bearer test-access');
    setApiToken('');
    await client.listStudies();
    expect(new Headers(fetch.mock.calls[1][1].headers).has('Authorization')).toBe(false);
  });

  it('also authenticates uploads that use XHR for progress', async () => {
    const headers: Record<string, string> = {};
    const xhr = {
      open: vi.fn(), setRequestHeader: (key: string, value: string) => { headers[key] = value; },
      upload: {}, status: 202, responseText: '{"study_id":"s","job_id":"j"}',
      onload: null as (() => void) | null,
      send() { this.onload?.(); },
    };
    const client = createApiClient({token: () => 'upload-access',
      xhrFactory: () => xhr as unknown as XMLHttpRequest});
    const created = await client.createStudy([{name: 'scan.bin', file: new Blob(['x'])}], {onProgress: vi.fn()});
    expect(created.study_id).toBe('s');
    expect(headers.Authorization).toBe('Bearer upload-access');
  });
});
