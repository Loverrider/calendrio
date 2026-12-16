"use client";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Chip } from "@/components/ui/Chip";
import { TOPICS } from "@/lib/topics";

export function InterestPicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const reduce = useReducedMotion();
  const has = (k: string) => value.includes(k);

  const toggleRoot = (key: string, childKeys: string[]) => {
    if (has(key)) onChange(value.filter((k) => k !== key && !childKeys.includes(k)));
    else onChange([...value, key]);
  };
  const toggleChild = (root: string, key: string) => {
    if (has(key)) onChange(value.filter((k) => k !== key));
    else onChange([...new Set([...value, root, key])]);
  };

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap gap-3" role="group" aria-label="Categorie">
        {TOPICS.map((t) => (
          <Chip key={t.key} pressed={has(t.key)} onClick={() => toggleRoot(t.key, (t.children ?? []).map((c) => c.key))} className="min-h-14 px-6 text-base">
            {t.label}
          </Chip>
        ))}
      </div>
      <AnimatePresence initial={false}>
        {TOPICS.filter((t) => t.children?.length && has(t.key)).map((t) => (
          <motion.section
            key={t.key}
            aria-label={`Dettagli ${t.label}`}
            initial={reduce ? { opacity: 0 } : { opacity: 0, height: 0 }}
            animate={reduce ? { opacity: 1 } : { opacity: 1, height: "auto" }}
            exit={reduce ? { opacity: 0 } : { opacity: 0, height: 0 }}
            transition={reduce ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 30 }}
            className="overflow-hidden"
          >
            <p className="label-caps mb-3">{t.label} · affina (facoltativo)</p>
            <div className="flex flex-wrap gap-2 pb-1">
              {t.children!.map((c) => (
                <Chip key={c.key} pressed={has(c.key)} onClick={() => toggleChild(t.key, c.key)}>
                  {c.label}
                </Chip>
              ))}
            </div>
          </motion.section>
        ))}
      </AnimatePresence>
    </div>
  );
}
