import { defaultKindFor, FOLLOW_CATEGORIES, type AttractionHit, type FollowCategory } from "@/lib/contracts";
import { addDaysKey, eachDayKey, localDateKey, romeMidnightIso } from "@/lib/dates";
import { TOPICS } from "@/lib/topics";
import type { AttractionEventQuery, AttractionQuery, EventProvider, EventQuery, ExternalEvent, ProviderResult } from "./types";

interface Leaf {
  key: string;
  titles: string[];
}

const TITLES: Record<string, string[]> = {
  "music.rock": ["Rock Night al Capannone", "Riff in Piazza"],
  "music.techno": ["Notte Techno al Magazzino", "Warehouse Elettronica"],
  "music.jazz": ["Jazz in Cortile", "Serata Blues al Naviglio"],
  "music.classica": ["Concerto d'Autunno", "Sinfonie al Conservatorio"],
  "music.hiphop": ["Rap Session al Club", "Barre e Beat"],
  "music.indie": ["Indie Live al Circolo", "Serata Alternative"],
  "music.pop": ["Pop Arena Tour", "Notte Pop al Teatro"],
  "music.metal": ["Metal Fest al Fabbrica", "Tuoni e Fulmini Live"],
  "music.italiana": ["Cantautori in Osteria", "Serata Canzone Italiana"],
  "arts.teatro": ["Il Misantropo al Teatro Nuovo", "Musical sotto le Stelle"],
  "arts.danza": ["Lago dei Cigni Moderno", "Danza Contemporanea al Foyer"],
  "arts.mostre": ["Mostra Luci e Ombre", "Vernissage in Galleria"],
  "arts.comedy": ["Stand-up Club Milano", "Cabaret del Giovedì"],
  "arts.opera": ["Serata all'Opera", "Aida in Forma di Concerto"],
  "sport.calcio": ["Derby al Palazzetto", "Calcio: Big Match allo Stadio"],
  "sport.basket": ["Basket: Sfida di Rione", "Playoff al PalaSport"],
  "sport.tennis": ["Torneo di Tennis Open", "Finale Challenger"],
  "sport.motori": ["Gran Premio Cittadino", "Motor Show in Pista"],
  "sport.volley": ["Volley al Palazzetto", "Coppa di Pallavolo"],
  "sport.altri": ["Meeting di Atletica", "Maratonina d'Inverno"],
  "film.festival": ["Festival del Cinema Indipendente", "Rassegna Corti al Cinema"],
  family: ["Pomeriggio in Famiglia", "Teatro dei Burattini"],
};

function leaves(): Leaf[] {
  const out: Leaf[] = [];
  for (const t of TOPICS) {
    if (t.children?.length) for (const c of t.children) out.push({ key: c.key, titles: TITLES[c.key] ?? [c.label] });
    else out.push({ key: t.key, titles: TITLES[t.key] ?? [t.label] });
  }
  return out;
}

const VENUES = ["Magazzino 7", "Cortile Vecchio", "Palazzetto Centrale", "Teatro Nuovo", "Circolo Aurora", "Arena Est", "Casa della Musica"];

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function dayIndex(key: string): number {
  return Math.floor(Date.parse(`${key}T00:00:00Z`) / 86_400_000);
}

function matchesTopics(eventKey: string, wanted: string[]): boolean {
  if (wanted.length === 0) return true;
  return wanted.some((w) => eventKey === w || eventKey.startsWith(`${w}.`) || w.startsWith(`${eventKey}.`));
}

function make(q: EventQuery, dayKey: string, n: number, leaf: Leaf): ExternalEvent {
  const id = `fx-${dayKey}-${n}`;
  const h = hash(id);
  const bearing = ((h % 3600) / 3600) * 2 * Math.PI;
  const maxD = Math.max(2, 0.9 * q.radiusKm);
  const dist = 2 + (((h >>> 8) % 1000) / 1000) * (maxD - 2);
  const dLat = (dist * Math.cos(bearing)) / 111.32;
  const dLng = (dist * Math.sin(bearing)) / (111.32 * Math.cos((q.lat * Math.PI) / 180));
  const hour = 18 + (h % 5);
  const minute = ((h >>> 4) % 2) * 30;
  const local = `${dayKey}T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:00`;
  const mid = romeMidnightIso(dayKey);
  const startsAt = `${local}${mid.slice(-6)}`;
  const root = leaf.key.split(".")[0];
  return {
    id,
    source: "fixture",
    title: leaf.titles[h % leaf.titles.length],
    startsAt,
    allDay: false,
    localDate: localDateKey(startsAt),
    venueName: VENUES[h % VENUES.length],
    city: "Demo",
    lat: q.lat + dLat,
    lng: q.lng + dLng,
    url: `https://example.com/e/${id}`,
    imageUrl: null,
    topicKeys: leaf.key === root ? [root] : [leaf.key, root],
    priceMin: 10 + (h % 8) * 5,
    currency: "EUR",
  };
}

/** Nomi INVENTATI per la modalità demo: non corrispondono a persone o squadre reali. */
const FAKE_ATTRACTIONS: Record<FollowCategory, string[]> = {
  music: ["Le Lucciole Elettriche", "Marta Venti", "I Cani del Porto", "Duo Brina", "Orchestra del Tramonto", "Nebbia Rossa"],
  sport: ["AC Navigli", "Pallacanestro Lambro", "Volley Club Ticinese", "Tennis Club Brera", "Atletica Rogoredo"],
  arts: ["Compagnia del Molo", "Giulia Rimbalzi (comica)", "Teatro dei Venti Fogli", "Balletto Luce Nord"],
  film: ["Rassegna Corti di Brera", "Cineclub Darsena", "Festival Pellicola Viva"],
};

const FIXTURE_SUBTITLE: Record<FollowCategory, string> = {
  music: "Artista · demo",
  sport: "Squadra · demo",
  arts: "Spettacolo · demo",
  film: "Cinema · demo",
};

function slug(s: string): string {
  return s
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

function categoryOf(name: string, hint?: FollowCategory): FollowCategory {
  if (hint) return hint;
  const n = name.toLowerCase();
  return FOLLOW_CATEGORIES.find((c) => FAKE_ATTRACTIONS[c].some((x) => x.toLowerCase() === n)) ?? "music";
}

const ATTRACTION_TITLE: Record<FollowCategory, (name: string) => string> = {
  music: (n) => `${n} dal vivo`,
  sport: (n) => `${n} in campo`,
  arts: (n) => `${n} in scena`,
  film: (n) => n,
};

/** 1–2 eventi deterministici (dal nome) entro 0.3 x raggio, tra +5 e +60 giorni da `q.from`. */
function attractionEvents(q: AttractionEventQuery): ExternalEvent[] {
  const name = q.keyword.trim();
  const category = categoryOf(name, q.category);
  const seed = hash(name.toLowerCase());
  const count = 1 + (seed % 2);
  const today = localDateKey(q.from);
  const last = localDateKey(q.to);
  const events: ExternalEvent[] = [];
  for (let n = 0; n < count; n++) {
    const h = hash(`${name.toLowerCase()}#${n}`);
    const dayKey = addDaysKey(today, 5 + (h % 36) + n * 15);
    if (dayKey > last) continue;
    const id = `fx-attr-${slug(name) || "x"}-${n}`;
    const bearing = ((h % 3600) / 3600) * 2 * Math.PI;
    const dist = Math.max(0.5, 0.3 * q.radiusKm * (0.3 + (((h >>> 8) % 1000) / 1000) * 0.7));
    const hour = 19 + (h % 3);
    const startsAt = `${dayKey}T${String(hour).padStart(2, "0")}:00:00${romeMidnightIso(dayKey).slice(-6)}`;
    events.push({
      id,
      source: "fixture",
      title: ATTRACTION_TITLE[category](name),
      startsAt,
      allDay: false,
      localDate: localDateKey(startsAt),
      venueName: VENUES[h % VENUES.length],
      city: "Demo",
      lat: q.lat + (dist * Math.cos(bearing)) / 111.32,
      lng: q.lng + (dist * Math.sin(bearing)) / (111.32 * Math.cos((q.lat * Math.PI) / 180)),
      url: `https://example.com/e/${id}`,
      imageUrl: null,
      topicKeys: [category],
      priceMin: 15 + (h % 6) * 5,
      currency: "EUR",
    });
  }
  return events;
}

export function createFixtureProvider(): EventProvider {
  return {
    name: "fixture",
    async search(q: EventQuery): Promise<ProviderResult> {
      const all = leaves();
      const events: ExternalEvent[] = [];
      for (const dayKey of eachDayKey(localDateKey(q.from), localDateKey(q.to))) {
        const base = dayIndex(dayKey) * 3;
        for (let n = 0; n < 3; n++) {
          const leaf = all[(((base + n) % all.length) + all.length) % all.length];
          if (!matchesTopics(leaf.key, q.topicKeys)) continue;
          events.push(make(q, dayKey, n, leaf));
        }
      }
      return { events };
    },
    async searchAttractions(q: AttractionQuery): Promise<AttractionHit[]> {
      const keyword = q.keyword.trim();
      const needle = keyword.toLowerCase();
      const kind = defaultKindFor(q.category);
      const hits: AttractionHit[] = FAKE_ATTRACTIONS[q.category]
        .filter((n) => n.toLowerCase().includes(needle))
        .slice(0, 8)
        .map((name) => ({ id: `fx-attr-${slug(name)}`, name, imageUrl: null, subtitle: FIXTURE_SUBTITLE[q.category], kind, source: "fixture" }));
      return hits.length ? hits : [{ id: null, name: keyword, imageUrl: null, subtitle: null, kind, source: "fixture" }];
    },
    async searchByAttraction(q: AttractionEventQuery): Promise<ProviderResult> {
      return { events: attractionEvents(q) };
    },
  };
}

