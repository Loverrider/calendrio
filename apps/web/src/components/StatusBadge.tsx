import type { DataStatus } from '../api/types';

const TITLES: Record<DataStatus, string> = {
  MEASURED: 'Measured directly from a source (e.g. surface scan)',
  SEGMENTED: 'Segmented from an image volume',
  ESTIMATED: 'Estimated / inferred — not measured',
  MISSING: 'No data available for this structure',
};

export function StatusBadge({ status }: { status: DataStatus }) {
  return (
    <span className={`badge badge-${status.toLowerCase()}`} data-testid="status-badge" data-status={status} title={TITLES[status]}>
      {status}
    </span>
  );
}
