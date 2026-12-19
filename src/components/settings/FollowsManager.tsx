"use client";
import { useState } from "react";
import { FollowPicker } from "@/components/onboarding/FollowPicker";
import { CHAPTER_COPY } from "@/components/onboarding/model";
import { useToast } from "@/components/ui/Toast";
import { addFollow, listFollows, removeFollow } from "@/lib/actions/follows";
import type { Follow, FollowCategory, FollowInput } from "@/lib/contracts";
import { getTopic } from "@/lib/topics";

/** Una sezione per categoria. Ogni modifica si salva subito. */
export function FollowsManager({ initial, categories }: { initial: Follow[]; categories: FollowCategory[] }) {
  const toast = useToast();
  const [follows, setFollows] = useState(initial);

  const add = async (input: FollowInput) => {
    const res = await addFollow(input);
    if (!res.ok) return toast(res.error);
    // la lista vera arriva dal server: così la scheda nuova ha già il suo id
    setFollows(await listFollows());
  };

  const remove = async (category: FollowCategory, name: string) => {
    const target = follows.find((f) => f.category === category && f.name === name);
    if (!target) return;
    const before = follows;
    setFollows((list) => list.filter((f) => f.id !== target.id));
    const res = await removeFollow(target.id);
    if (!res.ok) {
      setFollows(before);
      toast(res.error);
    }
  };

  return (
    <div className="flex flex-col gap-8">
      {categories.map((cat) => (
        <section key={cat} className="flex flex-col gap-4 border-t border-line pt-8 first:border-t-0 first:pt-0" aria-labelledby={`follow-${cat}`}>
          <h2 id={`follow-${cat}`} className="t-title">
            {getTopic(cat)?.label}
          </h2>
          <FollowPicker
            category={cat}
            title={CHAPTER_COPY[cat].followTitle}
            follows={follows.filter((f) => f.category === cat)}
            totalCount={follows.length}
            onAdd={(input) => void add(input)}
            onRemove={(name) => void remove(cat, name)}
          />
        </section>
      ))}
    </div>
  );
}
