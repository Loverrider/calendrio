import { useEffect, useRef, useState, type RefObject } from 'react';
import { setApiToken } from '../api/client';

export function ApiAccess({ details, onApply }: { details: RefObject<HTMLDetailsElement>; onApply(): void }) {
  const [value, setValue] = useState('');
  const [active, setActive] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { if (expanded) input.current?.focus(); }, [expanded]);
  useEffect(() => {
    const outside = (event: PointerEvent) => {
      const el = details.current;
      if (el?.open && event.target instanceof Node && !el.contains(event.target)) el.open = false;
    };
    document.addEventListener('pointerdown', outside);
    return () => document.removeEventListener('pointerdown', outside);
  }, [details]);
  const dismiss = () => {
    if (!details.current) return;
    details.current.open = false;
    details.current.querySelector('summary')?.focus();
  };
  const apply = (token: string) => {
    setApiToken(token);
    setValue('');
    setActive(Boolean(token.trim()));
    dismiss();
    onApply();
  };
  return <details className="api-access" ref={details}
    onToggle={(event) => setExpanded(event.currentTarget.open)}
    onKeyDown={(event) => { if (event.key === 'Escape' && details.current?.open) { event.stopPropagation(); dismiss(); } }}>
    <summary title={active ? 'API access · token set' : 'API access'} aria-label={active ? 'API access · token set' : 'API access'}>
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 7h8m4 0h6M3 17h3m4 0h11"/><circle cx="13" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>
      </svg>
      <span>API access{active && <span className="token-dot" aria-hidden="true" />}</span>
    </summary>
    {expanded && <form onSubmit={(e) => { e.preventDefault(); apply(value); }}>
      <label>API token<input ref={input} type="password" autoComplete="off" spellCheck={false} value={value} data-testid="api-token"
        onChange={(e) => setValue(e.target.value)} /></label>
      <p className="small muted">Paste your session token to access protected studies. It stays in this tab.</p>
      <div className="row">
        <button type="submit" className="btn primary" data-testid="api-token-apply">Apply token</button>
        <button type="button" className="btn ghost" onClick={() => apply('')}>Clear token</button>
      </div>
    </form>}
  </details>;
}
