import { useRef, useState } from 'react';
import { setApiToken } from '../api/client';

export function ApiAccess({ onApply }: { onApply(): void }) {
  const [value, setValue] = useState('');
  const [active, setActive] = useState(false);
  const details = useRef<HTMLDetailsElement>(null);
  const apply = (token: string) => {
    setApiToken(token);
    setValue('');
    setActive(Boolean(token.trim()));
    if (details.current) details.current.open = false;
    onApply();
  };
  return <details className="api-access" ref={details}>
    <summary>API access{active ? ' · token set' : ''}</summary>
    <form onSubmit={(e) => { e.preventDefault(); apply(value); }}>
      <label>API token<input type="password" autoComplete="off" value={value} data-testid="api-token"
        onChange={(e) => setValue(e.target.value)} /></label>
      <p className="small muted">Used for this open page only. Required when the server has a shared token.</p>
      <button type="submit" className="btn small" data-testid="api-token-apply">Apply token</button>
      <button type="button" className="btn small ghost" onClick={() => apply('')}>Clear token</button>
    </form>
  </details>;
}
