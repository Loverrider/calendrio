"use client";
import { AnimatePresence, motion, useDragControls, useReducedMotion, type PanInfo } from "framer-motion";
import { useId, useRef, type ReactNode } from "react";
import { useIsDesktop } from "@/components/ui/useMedia";
import { CloseIcon } from "./Icons";
import { useDialog } from "./useDialog";

const IOS = [0.32, 0.72, 0, 1] as const;
const CENTER = [0.165, 0.84, 0.44, 1] as const;
const OUT_STRONG = [0.23, 1, 0.32, 1] as const;

interface QSheetProps {
  open: boolean;
  onClose: () => void;
  title: string;
  /** Sopra il titolo (es. chi è, "1 di 3"). */
  eyebrow?: ReactNode;
  children: ReactNode;
  /** Azioni fisse in basso. */
  footer?: ReactNode;
  zIndex?: number;
}

/** Riga di dettaglio per i fogli: icona + valore, con l'etichetta solo per gli screen reader. Va dentro un `<dl>`. */
export function SheetDetail({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex items-start gap-3">
      <span className="mt-0.5 shrink-0 text-ink-2">{icon}</span>
      <div className="min-w-0">
        <dt className="sr-only">{label}</dt>
        <dd className="t-body">{children}</dd>
      </div>
    </div>
  );
}

/**
 * Foglio comune Quarzo: attaccato in basso su telefono (si chiude trascinando da maniglia o intestazione),
 * dialog centrato da 768px in su. Focus trap, Escape e ritorno del focus da `useDialog`.
 */
export function QSheet({ open, onClose, title, eyebrow, children, footer, zIndex = 50 }: QSheetProps) {
  const reduce = useReducedMotion();
  const desktop = useIsDesktop();
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const controls = useDragControls();
  useDialog(open, panel, onClose);

  const canDrag = !desktop && !reduce;
  const hidden = reduce ? { opacity: 0 } : desktop ? { opacity: 0, scale: 0.96 } : { y: "100%" };
  const shown = reduce ? { opacity: 1 } : desktop ? { opacity: 1, scale: 1 } : { y: 0 };
  const transition = reduce ? { duration: 0.2, ease: OUT_STRONG } : desktop ? { duration: 0.2, ease: CENTER } : { duration: 0.5, ease: IOS };

  const onDragEnd = (_: unknown, info: PanInfo) => {
    if (info.offset.y > 120 || info.velocity.y > 600) onClose();
  };

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 flex items-end justify-center md:items-center" style={{ zIndex }}>
          <motion.div
            className="absolute inset-0 bg-ink/30"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2, ease: OUT_STRONG }}
            onClick={onClose}
            aria-hidden="true"
          />
          <motion.div
            ref={panel}
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            tabIndex={-1}
            initial={hidden}
            animate={shown}
            exit={hidden}
            transition={transition}
            drag={canDrag ? "y" : false}
            dragControls={controls}
            dragListener={false}
            dragConstraints={{ top: 0, bottom: 0 }}
            dragElastic={{ top: 0.08, bottom: 1 }}
            dragMomentum={false}
            dragTransition={{ bounceStiffness: 700, bounceDamping: 50 }}
            onDragEnd={onDragEnd}
            className="relative flex max-h-[92dvh] w-full flex-col overflow-hidden rounded-t-[28px] bg-quartz-50 text-ink shadow-[0_-1px_0_rgb(29_27_25/0.06),0_-24px_48px_-24px_rgb(29_27_25/0.25)] outline-none md:max-w-[480px] md:rounded-[28px] md:shadow-[0_0_0_1px_rgb(29_27_25/0.06),0_32px_64px_-24px_rgb(29_27_25/0.35)]"
          >
            <div onPointerDown={canDrag ? (e) => controls.start(e) : undefined} style={canDrag ? { touchAction: "none" } : undefined} className="shrink-0">
              <div className="flex justify-center pt-3 pb-1 md:hidden" aria-hidden="true">
                <div className="h-[5px] w-9 rounded-full bg-ink/15" />
              </div>
              <div className="flex items-start justify-between gap-3 px-5 pt-1 pb-3 md:pt-6">
                <div className="min-w-0 flex-1 pt-1.5">
                  {eyebrow && <div className="t-caption mb-1.5">{eyebrow}</div>}
                  <h2 id={titleId} className="t-title break-words">
                    {title}
                  </h2>
                </div>
                <button
                  type="button"
                  onClick={onClose}
                  onPointerDown={(e) => e.stopPropagation()}
                  aria-label="Chiudi"
                  className="press q-focus flex size-11 shrink-0 items-center justify-center rounded-full bg-ink/[0.05] text-ink"
                >
                  <CloseIcon className="size-5" />
                </button>
              </div>
            </div>
            <div className={`min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 ${footer ? "pb-4" : "pb-[max(1.25rem,env(safe-area-inset-bottom))]"}`}>{children}</div>
            {footer && <div className="shrink-0 border-t border-line bg-quartz-50 px-5 pt-3 pb-[max(1.25rem,env(safe-area-inset-bottom))]">{footer}</div>}
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
