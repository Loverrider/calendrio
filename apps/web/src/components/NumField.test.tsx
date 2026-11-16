import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { NumField } from './NumField';

describe('NumField inside a form', () => {
  it('does not block submission for server-provided values that are not multiples of the nominal step', () => {
    const onSubmit = vi.fn((e: React.FormEvent) => e.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <NumField label="ROI" value={36.35195941421686} step={1} testId="roi" onChange={() => {}} />
        <NumField label="Y" value={-46.84175257731959} step={0.1} testId="y" onChange={() => {}} />
        <button type="submit">go</button>
      </form>,
    );
    expect((screen.getByTestId('roi') as HTMLInputElement).validity.stepMismatch).toBe(false);
    expect((screen.getByTestId('y') as HTMLInputElement).validity.stepMismatch).toBe(false);
    fireEvent.click(screen.getByText('go'));
    expect(onSubmit).toHaveBeenCalledTimes(1);
  });
});
