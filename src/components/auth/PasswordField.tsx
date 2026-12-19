"use client";
import { useState } from "react";
import { EyeIcon, EyeOffIcon } from "@/components/ui/quartz/Icons";
import { fieldAria, QField } from "@/components/ui/quartz/QField";

interface PasswordFieldProps {
  id: string;
  label?: string;
  autoComplete: "current-password" | "new-password";
  hint?: string;
  error?: string | null;
  enterKeyHint?: "go" | "done" | "next";
}

/** Password non controllata (mai rimandata al server in chiaro) con tasto mostra/nascondi da 44px. */
export function PasswordField({ id, label = "Password", autoComplete, hint, error, enterKeyHint = "go" }: PasswordFieldProps) {
  const [shown, setShown] = useState(false);
  return (
    <QField id={id} label={label} hint={hint} error={error}>
      <div className="relative">
        <input
          {...fieldAria(id, error, hint)}
          name="password"
          type={shown ? "text" : "password"}
          autoComplete={autoComplete}
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          enterKeyHint={enterKeyHint}
          className="q-input pr-14"
        />
        <button
          type="button"
          onClick={() => setShown((s) => !s)}
          aria-label={shown ? "Nascondi password" : "Mostra password"}
          aria-pressed={shown}
          className="press q-focus absolute top-1 right-1 flex size-11 items-center justify-center rounded-xl text-ink-2"
        >
          {shown ? <EyeOffIcon /> : <EyeIcon />}
        </button>
      </div>
    </QField>
  );
}
