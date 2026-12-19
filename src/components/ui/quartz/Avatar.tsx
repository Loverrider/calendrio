"use client";
import Image from "next/image";
import { useState } from "react";
import type { FollowKind } from "@/lib/contracts";

interface AvatarProps {
  name: string;
  imageUrl: string | null;
  kind: FollowKind;
  /** Lato in px: 40 (avvisi), 44 (suggerimenti), 48 (schede). */
  size?: 40 | 44 | 48;
}

/** 1–2 iniziali dalle prime due parole che iniziano con una lettera o cifra (salta "(", "&" ecc.). */
function initials(name: string): string {
  const words = name.match(/[\p{L}\p{N}][\p{L}\p{N}'’.-]*/gu) ?? [];
  return words
    .slice(0, 2)
    .map((w) => Array.from(w)[0])
    .join("")
    .toUpperCase();
}

/** Persone = cerchio con foto, squadre = quadrato bianco con stemma intero, altro = quadrato con foto. Senza foto: iniziali. */
export function Avatar({ name, imageUrl, kind, size = 44 }: AvatarProps) {
  const [failed, setFailed] = useState<string | null>(null);
  const showImage = imageUrl !== null && failed !== imageUrl;
  const shape = kind === "artist" || kind === "athlete" ? "rounded-full" : "rounded-xl";
  const frame = `relative flex shrink-0 items-center justify-center overflow-hidden ${shape}`;

  if (!showImage) {
    return (
      <span
        aria-hidden="true"
        style={{ width: size, height: size }}
        className={`${frame} bg-quartz-200 text-[15px] leading-none font-semibold text-ink-2`}
      >
        {initials(name)}
      </span>
    );
  }
  const crest = kind === "team";
  return (
    <span
      aria-hidden="true"
      style={{ width: size, height: size }}
      className={`${frame} ${crest ? "border border-line bg-white" : "bg-quartz-200"}`}
    >
      <Image
        src={imageUrl}
        alt=""
        width={size}
        height={size}
        unoptimized
        loading="lazy"
        decoding="async"
        referrerPolicy="no-referrer"
        onError={() => setFailed(imageUrl)}
        className={crest ? "size-full object-contain p-1" : "size-full object-cover"}
      />
    </span>
  );
}
