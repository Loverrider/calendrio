import type { ButtonHTMLAttributes } from "react";

export function Chip({
  pressed,
  className = "",
  ...props
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-pressed"> & { pressed: boolean }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      className={`focus-ring min-h-11 rounded-full border px-4 text-sm transition ${
        pressed
          ? "border-accent/60 bg-accent/15 text-accent"
          : "border-white/12 bg-white/[0.03] text-ink/80 hover:bg-white/[0.08]"
      } ${className}`}
      {...props}
    />
  );
}
