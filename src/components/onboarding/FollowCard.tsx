"use client";
import { motion, useReducedMotion } from "framer-motion";
import { Avatar } from "@/components/ui/quartz/Avatar";
import { CloseIcon } from "@/components/ui/quartz/Icons";
import type { FollowInput } from "@/lib/contracts";

const EASE = [0.23, 1, 0.32, 1] as const;

interface FollowCardProps {
  follow: FollowInput;
  onRemove: () => void;
}

/** Scheda di chi si segue: immagine, nome, sottotitolo e pulsante per rimuoverlo. Va dentro AnimatePresence. */
export function FollowCard({ follow, onRemove }: FollowCardProps) {
  const reduce = useReducedMotion();
  return (
    <motion.li
      initial={reduce ? false : { opacity: 0, scale: 0.97 }}
      animate={{ opacity: 1, scale: 1, transition: { duration: reduce ? 0 : 0.18, ease: EASE } }}
      exit={{ opacity: 0, transition: { duration: reduce ? 0 : 0.15 } }}
      className="flex min-h-16 items-center gap-3 rounded-[18px] border border-line bg-white/80 py-2 pr-2 pl-2.5"
    >
      <Avatar name={follow.name} imageUrl={follow.imageUrl} kind={follow.kind} size={48} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-base leading-5 font-semibold text-ink">{follow.name}</p>
        {follow.subtitle && <p className="truncate text-[13px] leading-[18px] text-ink-2">{follow.subtitle}</p>}
      </div>
      <button
        type="button"
        onClick={onRemove}
        aria-label={`Rimuovi ${follow.name}`}
        className="press q-focus flex size-11 shrink-0 items-center justify-center rounded-full text-ink-2"
      >
        <CloseIcon className="size-4" />
      </button>
    </motion.li>
  );
}
