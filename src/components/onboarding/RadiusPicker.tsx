"use client";
import { motion, useReducedMotion } from "framer-motion";

export const RADIUS_MIN = 5;
export const RADIUS_MAX = 500;

/** Raggio visivo (0..1) su scala logaritmica. */
function norm(km: number) {
  return Math.log(km / RADIUS_MIN) / Math.log(RADIUS_MAX / RADIUS_MIN);
}

export function RadiusPicker({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  const reduce = useReducedMotion();
  const r = 14 + norm(value) * 86; // 14..100 nel viewBox 220
  const spring = reduce ? { duration: 0 } : { type: "spring" as const, stiffness: 260, damping: 30 };
  return (
    <div className="flex flex-col items-center gap-6">
      <svg viewBox="0 0 220 220" className="size-56" role="img" aria-label={`Raggio di ${value} chilometri`}>
        {[1, 0.66, 0.36].map((f, i) => (
          <motion.circle
            key={f}
            cx="110"
            cy="110"
            fill={i === 0 ? "rgba(168,216,255,0.05)" : "none"}
            stroke="rgba(168,216,255,0.35)"
            strokeWidth="1"
            strokeDasharray={i === 0 ? undefined : "2 5"}
            initial={false}
            animate={{ r: r * f, opacity: 1 - i * 0.2 }}
            transition={spring}
          />
        ))}
        <circle cx="110" cy="110" r="10" fill="rgba(168,216,255,0.18)" />
        <circle cx="110" cy="110" r="4" fill="#a8d8ff" />
      </svg>
      <p className="text-2xl font-light tracking-tight" aria-live="polite">
        Fino a {value} km
      </p>
      <div className="flex w-full items-center gap-4">
        <span className="whitespace-nowrap text-xs text-white/50">{RADIUS_MIN} km</span>
        <input
          type="range"
          aria-label="Raggio di viaggio in chilometri"
          min={RADIUS_MIN}
          max={RADIUS_MAX}
          step={5}
          value={value}
          onChange={(e) => onChange(Number(e.target.value))}
          className="focus-ring h-11 w-full cursor-pointer accent-[#a8d8ff]"
        />
        <span className="whitespace-nowrap text-xs text-white/50">{RADIUS_MAX} km</span>
      </div>
    </div>
  );
}
