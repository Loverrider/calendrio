"use client";
import { QChip } from "@/components/ui/quartz/QChip";
import type { FollowCategory, FollowInput } from "@/lib/contracts";
import { getTopic } from "@/lib/topics";
import { FollowPicker } from "./FollowPicker";
import { CHAPTER_COPY, isFollowCategory } from "./model";

interface ChapterStepProps {
  topicKey: string;
  /** Posizione tra i capitoli scelti (1-based) e totale. */
  index: number;
  count: number;
  selectedChildren: string[];
  follows: FollowInput[];
  totalFollows: number;
  onToggleChild: (key: string) => void;
  onAddFollow: (input: FollowInput) => void;
  onRemoveFollow: (category: FollowCategory, name: string) => void;
}

export function ChapterStep({ topicKey, index, count, selectedChildren, follows, totalFollows, onToggleChild, onAddFollow, onRemoveFollow }: ChapterStepProps) {
  const topic = getTopic(topicKey);
  const copy = CHAPTER_COPY[topicKey];
  if (!topic || !copy) return null;
  const category = isFollowCategory(topicKey) ? topicKey : null;
  return (
    <div className="flex flex-col gap-8">
      <section className="flex flex-col gap-5" aria-labelledby={`chapter-${topicKey}`}>
        <div className="flex flex-col gap-2">
          <p className="t-caption">{count > 1 ? `${topic.label} · ${index} di ${count}` : topic.label}</p>
          <h1 id={`chapter-${topicKey}`} data-step-heading tabIndex={-1} className="t-display outline-none">
            {copy.title}
          </h1>
          <p className="t-body text-ink-2">Facoltativo: scegli quello che ti somiglia.</p>
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label={`Sottogeneri di ${topic.label}`}>
          {topic.children?.map((c) => (
            <QChip key={c.key} pressed={selectedChildren.includes(c.key)} onClick={() => onToggleChild(c.key)}>
              {c.label}
            </QChip>
          ))}
        </div>
      </section>
      {category && (
        <section className="border-t border-line pt-8">
          <FollowPicker
            key={category}
            category={category}
            title={copy.followTitle}
            follows={follows}
            totalCount={totalFollows}
            onAdd={onAddFollow}
            onRemove={(name) => onRemoveFollow(category, name)}
          />
        </section>
      )}
    </div>
  );
}
