"use client";
import { useId, type CSSProperties } from "react";

const RADIUS_MIN = 5;
const RADIUS_MAX = 500;

/** Raggio visivo (0..1) su scala logaritmica. */
function norm(km: number) {
  return Math.log(km / RADIUS_MIN) / Math.log(RADIUS_MAX / RADIUS_MIN);
}

export function RadiusSlider({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  const id = useId();
  const r = 12 + norm(value) * 56; // 12..68 nel viewBox 140
  const progress = ((value - RADIUS_MIN) / (RADIUS_MAX - RADIUS_MIN)) * 100;
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-4">
        <output htmlFor={id} aria-live="polite" className="font-display text-[48px] leading-[52px] font-semibold tracking-[-0.03em]">
          {value} km
        </output>
        <svg viewBox="0 0 140 140" className="size-24 shrink-0" aria-hidden="true">
          <circle cx="70" cy="70" r={r} fill="#e9cfc8" fillOpacity="0.55" stroke="#1d1b19" strokeOpacity="0.35" />
          <circle cx="70" cy="70" r={r * 0.62} fill="none" stroke="#1d1b19" strokeOpacity="0.2" strokeDasharray="2 4" />
          <circle cx="70" cy="70" r="4" fill="#1d1b19" />
        </svg>
      </div>
      <div>
        <input
          id={id}
          type="range"
          aria-label="Raggio in chilometri"
          min={RADIUS_MIN}
          max={RADIUS_MAX}
          step={5}
          value={value}
          onChange={(e) => onChange(Number(e.target.value))}
          className="q-range"
          style={{ "--p": `${progress}%` } as CSSProperties}
        />
        <div className="t-caption flex justify-between" aria-hidden="true">
          <span>{RADIUS_MIN} km</span>
          <span>{RADIUS_MAX} km</span>
        </div>
      </div>
    </div>
  );
}
