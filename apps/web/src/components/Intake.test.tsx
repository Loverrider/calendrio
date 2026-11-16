import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { App } from '../App';

const json = (b: unknown, status = 200) => new Response(JSON.stringify(b), { status, headers: { 'Content-Type': 'application/json' } });

describe('Intake screen', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.endsWith('/health')) return Promise.resolve(json({ status: 'ok', engine_version: '0.1.0' }));
        if (url.endsWith('/studies')) return Promise.resolve(json([{ study_id: 'abcdef123456', created_at: '2024-01-01T00:00:00Z', n_sources: 2, n_layers: 3, status: 'ready' }]));
        return Promise.resolve(json({ detail: 'nope' }, 404));
      }),
    );
  });
  afterEach(() => vi.unstubAllGlobals());

  it('lists studies from the API and asks for confirmation before deleting', async () => {
    render(<App />);
    expect(await screen.findByTestId('study-row-abcdef123456')).toBeInTheDocument();
    expect(screen.getByTestId('study-open-abcdef123456')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('study-delete-abcdef123456'));
    expect(screen.getByTestId('study-delete-confirm-abcdef123456')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId('api-health')).toHaveTextContent('API ok'));
  });

  it('shows selected files with sizes and enables upload', async () => {
    render(<App />);
    const input = screen.getByTestId('file-input') as HTMLInputElement;
    expect(screen.getByTestId('upload-button')).toBeDisabled();
    const f = new File([new Uint8Array(2048)], 'skin.stl');
    fireEvent.change(input, { target: { files: [f] } });
    expect(await screen.findByTestId('file-item')).toHaveTextContent('skin.stl');
    expect(screen.getByTestId('file-item')).toHaveTextContent('2.00 KB');
    expect(screen.getByTestId('upload-button')).toBeEnabled();
  });
});
