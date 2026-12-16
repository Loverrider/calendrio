export interface TopicNode {
  key: string;
  label: string;
  emoji?: never;
  tmSegmentId?: string;
  tmGenreNames?: string[];
  children?: TopicNode[];
}

// ID dei segmenti Ticketmaster (classifications). Presi dalla documentazione
// pubblica di Ticketmaster: NON verificabili dal vivo da questo ambiente.
export const TM_SEGMENTS = {
  music: "KZFzniwnSyZfZ7v7nJ",
  arts: "KZFzniwnSyZfZ7v7na",
  sport: "KZFzniwnSyZfZ7v7nE",
  film: "KZFzniwnSyZfZ7v7nn",
  miscellaneous: "KZFzniwnSyZfZ7v7n1",
} as const;

export const TOPICS: TopicNode[] = [
  {
    key: "music",
    label: "Musica",
    tmSegmentId: TM_SEGMENTS.music,
    children: [
      { key: "music.rock", label: "Rock", tmGenreNames: ["Rock"] },
      { key: "music.techno", label: "Techno / Elettronica", tmGenreNames: ["Dance/Electronic", "Electronic", "Techno", "House"] },
      { key: "music.jazz", label: "Jazz", tmGenreNames: ["Jazz", "Blues"] },
      { key: "music.classica", label: "Classica", tmGenreNames: ["Classical", "Opera"] },
      { key: "music.hiphop", label: "Hip-hop / Rap", tmGenreNames: ["Hip-Hop/Rap", "Rap"] },
      { key: "music.indie", label: "Indie / Alternative", tmGenreNames: ["Alternative", "Indie"] },
      { key: "music.pop", label: "Pop", tmGenreNames: ["Pop"] },
      { key: "music.metal", label: "Metal", tmGenreNames: ["Metal"] },
      { key: "music.italiana", label: "Musica italiana", tmGenreNames: ["Italian", "Cantautori", "Pop Italiano"] },
    ],
  },
  {
    key: "arts",
    label: "Arte & Cultura",
    tmSegmentId: TM_SEGMENTS.arts,
    children: [
      { key: "arts.teatro", label: "Teatro", tmGenreNames: ["Theatre", "Drama", "Musical"] },
      { key: "arts.danza", label: "Danza", tmGenreNames: ["Dance", "Ballet"] },
      { key: "arts.mostre", label: "Mostre & Arte", tmGenreNames: ["Fine Art", "Visual Arts", "Exhibition"] },
      { key: "arts.comedy", label: "Comedy & Cabaret", tmGenreNames: ["Comedy"] },
      { key: "arts.opera", label: "Opera", tmGenreNames: ["Opera"] },
    ],
  },
  {
    key: "sport",
    label: "Sport",
    tmSegmentId: TM_SEGMENTS.sport,
    children: [
      { key: "sport.calcio", label: "Calcio", tmGenreNames: ["Soccer", "Football"] },
      { key: "sport.basket", label: "Basket", tmGenreNames: ["Basketball"] },
      { key: "sport.tennis", label: "Tennis", tmGenreNames: ["Tennis"] },
      { key: "sport.motori", label: "Motori", tmGenreNames: ["Motorsports/Racing", "Motorsports"] },
      { key: "sport.volley", label: "Pallavolo", tmGenreNames: ["Volleyball"] },
      { key: "sport.altri", label: "Altri sport" },
    ],
  },
  {
    key: "film",
    label: "Cinema",
    tmSegmentId: TM_SEGMENTS.film,
    children: [{ key: "film.festival", label: "Festival", tmGenreNames: ["Festival"] }],
  },
  {
    key: "family",
    label: "Famiglia & Bambini",
    tmSegmentId: TM_SEGMENTS.miscellaneous,
    tmGenreNames: ["Family", "Children's Theatre", "Children's Music"],
  },
];

const index = new Map<string, TopicNode>();
(function walk(nodes: TopicNode[]) {
  for (const n of nodes) {
    index.set(n.key, n);
    if (n.children) walk(n.children);
  }
})(TOPICS);

export function getTopic(key: string): TopicNode | undefined {
  return index.get(key);
}

export function parentKey(key: string): string | null {
  const i = key.lastIndexOf(".");
  return i === -1 ? null : key.slice(0, i);
}

export function allTopicKeys(): string[] {
  return [...index.keys()];
}

function rootKey(key: string): string {
  return key.split(".")[0];
}

export function segmentIdsFor(keys: string[]): string[] {
  const ids = new Set<string>();
  for (const k of keys) {
    const id = getTopic(rootKey(k))?.tmSegmentId;
    if (id) ids.add(id);
  }
  return [...ids];
}

export function topicKeysFromClassification(
  segmentName?: string,
  genreName?: string,
  subGenreName?: string,
): string[] {
  const norm = (s?: string) => s?.trim().toLowerCase();
  const seg = norm(segmentName);
  const names = [norm(genreName), norm(subGenreName)].filter((x): x is string => !!x);
  const result = new Set<string>();

  const segmentRoot: Record<string, string> = {
    music: "music",
    "arts & theatre": "arts",
    "arts and theatre": "arts",
    sports: "sport",
    sport: "sport",
    film: "film",
  };
  const root = seg ? segmentRoot[seg] : undefined;
  if (root) result.add(root);

  const matches = (n: TopicNode) => n.tmGenreNames?.some((g) => names.includes(g.toLowerCase())) ?? false;
  for (const top of TOPICS) {
    // con un segmento noto si cercano i generi solo sotto la sua radice (e "family")
    if (seg && top.key !== root && top.key !== "family") continue;
    if (matches(top)) result.add(top.key);
    for (const c of top.children ?? []) {
      if (matches(c)) {
        result.add(c.key);
        result.add(top.key);
      }
    }
  }
  return [...result];
}

export function topicLabel(key: string): string {
  return getTopic(key)?.label ?? key;
}
