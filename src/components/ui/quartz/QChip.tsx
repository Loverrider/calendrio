import type { ButtonHTMLAttributes } from "react";
import { CheckIcon } from "./Icons";

/** Chip selezionabile (pillola da 44px). Selezionato = fondo scuro + segno di spunta. */
export function QChip({
  pressed,
  className = "",
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { pressed: boolean }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      className={`press q-focus inline-flex min-h-11 items-center gap-1.5 rounded-full border px-4 text-[15px] font-medium ${
        pressed ? "border-ink bg-ink text-quartz-50" : "border-line bg-white/70 text-ink"
      } ${className}`}
      {...props}
    >
      {pressed && <CheckIcon className="size-4 shrink-0" />}
      {children}
    </button>
  );
}
