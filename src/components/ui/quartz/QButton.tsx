import type { ButtonHTMLAttributes } from "react";

type Variant = "primary" | "secondary" | "ghost";

const styles: Record<Variant, string> = {
  primary: "h-[52px] rounded-2xl bg-ink px-6 font-semibold text-quartz-50",
  secondary: "h-[52px] rounded-2xl border border-line bg-white px-6 font-semibold text-ink",
  ghost: "min-h-11 rounded-xl px-3 font-medium text-ink-2 underline decoration-ink/25 underline-offset-4",
};

/** Pulsante Quarzo. Resta attivo anche con campi incompleti: la validazione è inline. */
export function QButton({
  variant = "primary",
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type={type}
      className={`press q-focus inline-flex items-center justify-center gap-2 text-base disabled:cursor-default disabled:opacity-40 ${styles[variant]} ${className}`}
      {...props}
    />
  );
}
