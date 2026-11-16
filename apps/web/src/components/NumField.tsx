import { useEffect, useId, useState } from 'react';

interface Props {
  label: string;
  value: number;
  onChange: (n: number) => void;
  unit?: string;
  step?: number;
  min?: number;
  max?: number;
  testId?: string;
  disabled?: boolean;
}

export function NumField({ label, value, onChange, unit, step = 0.1, min, max, testId, disabled }: Props) {
  const id = useId();
  const [text, setText] = useState(String(value));
  useEffect(() => {
    if (Number(text) !== value) setText(String(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);
  const n = Number(text);
  const invalid = text.trim() === '' || !Number.isFinite(n) || (min !== undefined && n < min) || (max !== undefined && n > max);
  return (
    <label className="field" htmlFor={id}>
      <span className="field-label">
        {label}
        {unit && <span className="muted"> ({unit})</span>}
      </span>
      <input
        id={id}
        type="number"
        inputMode="decimal"
        value={text}
        // 'any': server-provided values (e.g. ROI radius 36.3519...) are not multiples of the nominal step, and a native
        // step mismatch silently blocks form submission. `step` only documents the nominal increment.
        step="any"
        data-nominal-step={step}
        min={min}
        max={max}
        disabled={disabled}
        aria-invalid={invalid}
        data-testid={testId}
        onChange={(e) => {
          setText(e.target.value);
          const v = Number(e.target.value);
          if (e.target.value.trim() !== '' && Number.isFinite(v)) onChange(v);
        }}
      />
    </label>
  );
}
