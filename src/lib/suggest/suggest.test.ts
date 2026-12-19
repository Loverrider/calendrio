import { describe, expect, it, vi } from "vitest";
import type { AttractionHit } from "@/lib/contracts";
import { mapDeezer, searchDeezer } from "./deezer";
import { safeImageUrl } from "./image-url";
import { suggestFollows } from "./index";
import { mapPlayers, mapTeams, searchPlayers, searchTeams } from "./thesportsdb";
import { mergeHits } from "./merge";
import { mapWikipedia, searchWikipedia } from "./wikipedia";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const text = (body: string) => new Response(body, { status: 200 });
const asFetch = (f: unknown) => f as unknown as typeof fetch;
const urlOf = (f: ReturnType<typeof vi.fn>, i = 0) => new URL((f.mock.calls[i] as unknown as [string])[0]);

const hit = (o: Partial<AttractionHit> & { name: string }): AttractionHit => ({
  id: null,
  imageUrl: null,
  subtitle: null,
  kind: "other",
  source: "fixture",
  ...o,
});

describe("safeImageUrl", () => {
  it.each([
    "https://cdn-images.dzcdn.net/images/artist/x/250x250.jpg",
    "https://r2.thesportsdb.com/images/media/team/badge/x.png",
    "https://upload.wikimedia.org/wikipedia/commons/a.jpg",
    "https://s1.ticketm.net/dam/a.jpg",
  ])("accetta %s", (u) => expect(safeImageUrl(u)).toBe(u));
  it.each([
    "http://cdn-images.dzcdn.net/a.jpg",
    "https://evil.example/a.jpg",
    "https://dzcdn.net.evil.example/a.jpg",
    "https://evildzcdn.net/a.jpg",
    "https://user:pw@cdn.dzcdn.net/a.jpg",
    "javascript:alert(1)",
    "data:image/png;base64,AAAA",
    "//thumb.wikimedia.org/a.jpg",
    "non un url",
    "",
    `https://cdn.dzcdn.net/${"a".repeat(500)}`,
  ])("scarta %s", (u) => expect(safeImageUrl(u)).toBeNull());
  it("scarta valori non stringa", () => {
    expect(safeImageUrl(null)).toBeNull();
    expect(safeImageUrl(undefined)).toBeNull();
    expect(safeImageUrl(42)).toBeNull();
  });
});

describe("deezer", () => {
  const body = {
    data: [
      { id: 1, name: "Radiohead", nb_fan: 4_100_000, picture_medium: "https://cdn-images.dzcdn.net/images/artist/a/250x250-000000-80-0-0.jpg" },
      { id: 2, name: "Radio Head Tribute", nb_fan: 120, picture_medium: "https://cdn-images.dzcdn.net/images/artist/b/250x250.jpg" },
      { id: 3, name: "radiohe", nb_fan: 10, picture_medium: "https://evil.example/x.jpg" },
      { id: 4, name: "Radiohead Cover Band", nb_fan: 5_000 },
      { nope: true },
    ],
    total: 5,
  };
  it("mappa gli artisti: sottotitolo con fan, filtro dei pochi fan, ordine per fan", () => {
    const hits = mapDeezer(body, "radiohe");
    expect(hits.map((h) => h.name)).toEqual(["Radiohead", "Radiohead Cover Band", "radiohe"]);
    expect(hits[0]).toEqual({
      id: null,
      name: "Radiohead",
      imageUrl: "https://cdn-images.dzcdn.net/images/artist/a/250x250-000000-80-0-0.jpg",
      subtitle: "Artista · 4,1\u00a0Mln fan",
      kind: "artist",
      source: "deezer",
      fans: 4_100_000,
    });
    // pochi fan ma nome uguale alla ricerca: resta; immagine di un host non consentito: scartata
    expect(hits[2].imageUrl).toBeNull();
    expect(hits.some((h) => h.name === "Radio Head Tribute")).toBe(false);
  });
  it("risposte invalide -> []", () => {
    expect(mapDeezer({ error: { code: 4 } }, "x")).toEqual([]);
    expect(mapDeezer("garbage", "x")).toEqual([]);
  });
  it("richiesta: URL, timeout, cache, User-Agent; non lancia mai", async () => {
    const f = vi.fn(async () => json(body));
    expect(await searchDeezer("radio head & co", asFetch(f))).toHaveLength(1 + 1);
    const u = urlOf(f);
    expect(u.origin + u.pathname).toBe("https://api.deezer.com/search/artist");
    expect(u.searchParams.get("q")).toBe("radio head & co");
    expect(u.searchParams.get("limit")).toBe("25");
    const init = (f.mock.calls[0] as unknown as [string, RequestInit & { next: { revalidate: number } }])[1];
    expect(init.next.revalidate).toBe(86_400);
    expect(init.signal).toBeInstanceOf(AbortSignal);
    expect((init.headers as Record<string, string>)["User-Agent"]).toBe("Orbit-calendar/0.1");
    expect(await searchDeezer("x", asFetch(vi.fn(async () => text("not json"))))).toEqual([]);
    expect(await searchDeezer("x", asFetch(vi.fn(async () => json({}, 500))))).toEqual([]);
    expect(await searchDeezer("x", asFetch(vi.fn(async () => { throw new Error("net"); })))).toEqual([]);
  });
});

describe("thesportsdb", () => {
  const teams = {
    teams: [
      { idTeam: "1", strTeam: "Inter", strSport: "Soccer", strLeague: "Italian Serie A", strCountry: "Italy", strBadge: "https://r2.thesportsdb.com/images/media/team/badge/inter.png" },
      { idTeam: "2", strTeam: "Olimpia Milano", strSport: "Basketball", strLeague: "Lega Basket Serie A", strBadge: "https://evil.example/b.png" },
      { idTeam: "3", strTeam: "Squadra X", strSport: "Cricket", strLeague: null, strBadge: null },
    ],
  };
  it("squadre: tipo team, stemma, sport in italiano e lega", () => {
    const hits = mapTeams(teams);
    expect(hits[0]).toEqual({
      id: null,
      name: "Inter",
      imageUrl: "https://r2.thesportsdb.com/images/media/team/badge/inter.png",
      subtitle: "Calcio · Italian Serie A",
      kind: "team",
      source: "thesportsdb",
    });
    expect(hits[1]).toMatchObject({ subtitle: "Basket · Lega Basket Serie A", imageUrl: null });
    expect(hits[2]).toMatchObject({ subtitle: "Cricket" });
  });
  it("teams null -> []", () => {
    expect(mapTeams({ teams: null })).toEqual([]);
  });
  it("giocatori: tipo athlete, strThumb poi strCutout, sottotitolo con squadra", () => {
    const hits = mapPlayers({
      player: [
        { idPlayer: "9", strPlayer: "Lautaro Martinez", strSport: "Soccer", strTeam: "Inter", strThumb: "https://r2.thesportsdb.com/t.jpg", strCutout: "https://r2.thesportsdb.com/c.png" },
        { idPlayer: "10", strPlayer: "Senza Foto", strSport: "Tennis", strTeam: null, strThumb: null, strCutout: "https://r2.thesportsdb.com/c2.png" },
      ],
    });
    expect(hits[0]).toMatchObject({ kind: "athlete", imageUrl: "https://r2.thesportsdb.com/t.jpg", subtitle: "Calcio · Inter" });
    expect(hits[1]).toMatchObject({ imageUrl: "https://r2.thesportsdb.com/c2.png", subtitle: "Tennis" });
  });
  it("risposta in testo semplice (chiave disabilitata) -> []", async () => {
    expect(await searchTeams("inter", asFetch(vi.fn(async () => text("Please use a valid key")))) ).toEqual([]);
    expect(await searchPlayers("inter", asFetch(vi.fn(async () => text("Please use a valid key"))))).toEqual([]);
  });
  it("URL con chiave pubblica di test, query codificata", async () => {
    const f = vi.fn(async () => json(teams));
    await searchTeams("a&b c", asFetch(f));
    const u = urlOf(f);
    expect(u.pathname).toBe("/api/v1/json/123/searchteams.php");
    expect(u.searchParams.get("t")).toBe("a&b c");
    const p = vi.fn(async () => json({ player: null }));
    expect(await searchPlayers("zzz", asFetch(p))).toEqual([]);
    expect(urlOf(p).pathname).toBe("/api/v1/json/123/searchplayers.php");
    expect(urlOf(p).searchParams.get("p")).toBe("zzz");
  });
});

describe("wikipedia", () => {
  const body = {
    pages: [
      { key: "Zelig", title: "Zelig", description: "programma televisivo comico", thumbnail: { url: "//upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Zelig.jpg/60px-Zelig.jpg" } },
      { key: "Zelig_(disambigua)", title: "Zelig (disambigua)", description: "pagina di disambiguazione di Wikipedia", thumbnail: null },
      { key: "Zelig_film", title: "Zelig (film)", description: "x".repeat(100), thumbnail: null },
      { key: "bad", title: "Evil", description: "d", thumbnail: { url: "//evil.example/60px-a.jpg" } },
    ],
  };
  it("salta le pagine di disambiguazione, porta la miniatura a 160px, taglia la descrizione a 60", () => {
    const hits = mapWikipedia(body, "arts");
    expect(hits.map((h) => h.name)).toEqual(["Zelig", "Zelig", "Evil"]);
    expect(hits[0]).toEqual({
      id: null,
      name: "Zelig",
      imageUrl: "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Zelig.jpg/120px-Zelig.jpg",
      subtitle: "programma televisivo comico",
      kind: "other",
      source: "wikipedia",
    });
    expect(hits[1].subtitle!.length).toBeLessThanOrEqual(60);
    expect(hits[2].imageUrl).toBeNull();
  });
  it("sport: solo pagine sportive, team o athlete; altre categorie: other", () => {
    const sport = {
      pages: [
        { key: "a", title: "Internet", description: "rete di computer" },
        { key: "b", title: "Interstellar", description: "film del 2014 diretto da Christopher Nolan" },
        { key: "c", title: "Football Club Internazionale Milano", description: "club calcistico italiano di Milano" },
        { key: "d", title: "Jannik Sinner", description: "tennista italiano (2001-)" },
        { key: "e", title: "Senza descrizione", description: null },
      ],
    };
    expect(mapWikipedia(sport, "sport").map((h) => [h.name, h.kind])).toEqual([
      ["Football Club Internazionale Milano", "team"],
      ["Jannik Sinner", "athlete"],
    ]);
    expect(mapWikipedia(sport, "film").map((h) => h.kind)).toEqual(["other", "other", "other", "other", "other"]);
  });
  it("toglie il qualificatore tra parentesi dal nome e tiene distinte le pagine con sottotitolo diverso", () => {
    const hits = mapWikipedia(
      { pages: [{ key: "1", title: "Zelig (film)", description: "film del 1983" }, { key: "2", title: "Zelig (programma televisivo)", description: "programma televisivo" }] },
      "arts",
    );
    expect(hits.map((h) => h.name)).toEqual(["Zelig", "Zelig"]);
    expect(mergeHits(hits, "zelig", "arts")).toHaveLength(2);
  });
  it("sport: ricerca full-text con i termini OR", async () => {
    const f = vi.fn(async () => json({ pages: [] }));
    await searchWikipedia("inter", "sport", asFetch(f));
    const u = urlOf(f);
    expect(u.origin + u.pathname).toBe("https://it.wikipedia.org/w/rest.php/v1/search/page");
    expect(u.searchParams.get("q")).toBe("inter calcio OR squadra OR club OR tennista OR pilota OR atleta");
    expect(u.searchParams.get("limit")).toBe("10");
  });
  it("richiesta e risposte invalide", async () => {
    const f = vi.fn(async () => json(body));
    await searchWikipedia("zelig", "arts", asFetch(f));
    const u = urlOf(f);
    expect(u.origin + u.pathname).toBe("https://it.wikipedia.org/w/rest.php/v1/search/title");
    expect(u.searchParams.get("q")).toBe("zelig");
    expect(u.searchParams.get("limit")).toBe("8");
    expect(await searchWikipedia("x", "arts", asFetch(vi.fn(async () => json({ nope: 1 }))))).toEqual([]);
    expect(await searchWikipedia("x", "arts", asFetch(vi.fn(async () => text("<html>"))))).toEqual([]);
  });
});

describe("mergeHits", () => {
  it("stesso nome (senza accenti, maiuscole, punteggiatura): un solo risultato con id TM e immagine migliore", () => {
    const merged = mergeHits(
      [
        hit({ id: "TM1", name: "Måneskin", source: "ticketmaster", kind: "artist", imageUrl: "https://s1.ticketm.net/m.jpg" }),
        hit({ name: "MANESKIN", source: "deezer", kind: "artist", imageUrl: "https://cdn-images.dzcdn.net/m.jpg", subtitle: "Artista · 5\u00a0Mln fan" }),
      ],
      "manes",
      "music",
    );
    expect(merged).toEqual([
      { id: "TM1", name: "MANESKIN", imageUrl: "https://cdn-images.dzcdn.net/m.jpg", subtitle: "Artista · 5\u00a0Mln fan", kind: "artist", source: "deezer" },
    ]);
  });
  it("sport: preferisce l'immagine di TheSportsDB; arti: la prima disponibile", () => {
    const sport = mergeHits(
      [hit({ name: "Inter", source: "wikipedia", imageUrl: "https://upload.wikimedia.org/a.jpg" }), hit({ name: "Inter", source: "thesportsdb", imageUrl: "https://r2.thesportsdb.com/a.png" })],
      "inter",
      "sport",
    );
    expect(sport[0].imageUrl).toBe("https://r2.thesportsdb.com/a.png");
    const arts = mergeHits([hit({ name: "Zelig", source: "ticketmaster", id: "T" }), hit({ name: "Zelig", source: "wikipedia", imageUrl: "https://upload.wikimedia.org/z.jpg" })], "zelig", "arts");
    expect(arts[0]).toMatchObject({ id: "T", imageUrl: "https://upload.wikimedia.org/z.jpg" });
  });
  it("ordina: esatto, poi inizia con la ricerca, poi il resto (stabile)", () => {
    const names = (q: string, ...n: string[]) => mergeHits(n.map((name) => hit({ name })), q, "music").map((h) => h.name);
    expect(names("muse", "The Muse", "Museum", "Muse", "Muse Tribute")).toEqual(["Muse", "Museum", "Muse Tribute", "The Muse"]);
  });
  it("musica: tra i nomi che corrispondono vince chi ha più fan, gli artisti simili dopo", () => {
    const music = (q: string, ...h: [string, number][]) =>
      mergeHits(h.map(([name, fans]) => hit({ name, fans, source: "deezer", kind: "artist" })), q, "music").map((x) => x.name);
    // "simba": il nome esatto ha pochi fan, SIMBA LA RUE ne ha di più e passa davanti
    expect(music("simba", ["Simba", 959], ["22simba", 891], ["SIMBA LA RUE", 25_844])).toEqual(["SIMBA LA RUE", "Simba", "22simba"]);
    // nome completo: l'artista cercato prima, poi i simili anche se più seguiti
    expect(music("simba la rue", ["Baby Gang", 110_562], ["SIMBA LA RUE", 25_844], ["Paky", 37_417])).toEqual(["SIMBA LA RUE", "Baby Gang", "Paky"]);
    // senza spazi: "simbalarue" corrisponde a "SIMBA LA RUE"
    expect(music("simbalarue", ["Baby Gang", 110_562], ["SIMBA LA RUE", 25_844])[0]).toBe("SIMBA LA RUE");
    // scritto male, nessun nome corrisponde: decide il numero di fan
    expect(music("simbaru", ["Sembari +", 3390], ["SIMBA LA RUE", 25_844], ["Simba Musical", 1342])).toEqual(["SIMBA LA RUE", "Sembari +", "Simba Musical"]);
  });
  it("musica: i fan arrivano anche quando Ticketmaster e Deezer si uniscono", () => {
    const [m] = mergeHits(
      [hit({ id: "TM9", name: "Simba La Rue", source: "ticketmaster", kind: "artist" }), hit({ name: "SIMBA LA RUE", source: "deezer", kind: "artist", fans: 25_844 })],
      "simba",
      "music",
    );
    expect(m).toMatchObject({ id: "TM9", name: "SIMBA LA RUE", fans: 25_844 });
  });
  it("altre categorie: l'ordine non usa i fan", () => {
    const names = mergeHits([hit({ name: "Inter Club", fans: 900 }), hit({ name: "Inter" })], "inter", "sport").map((h) => h.name);
    expect(names).toEqual(["Inter", "Inter Club"]);
  });
  it("massimo 8", () => {
    const many = Array.from({ length: 20 }, (_, i) => hit({ name: `Band ${i}` }));
    expect(mergeHits(many, "band", "music")).toHaveLength(8);
  });
});

describe("suggestFollows", () => {
  const route = (map: Record<string, unknown>) =>
    vi.fn(async (url: string) => {
      const u = new URL(url);
      const hit = Object.entries(map).find(([k]) => u.href.includes(k));
      return hit ? json(hit[1]) : json({}, 404);
    });

  it("musica: Ticketmaster + Deezer, unisce per nome", async () => {
    const f = route({ "api.deezer.com": { data: [{ id: 1, name: "Radiohead", nb_fan: 4_100_000, picture_medium: "https://cdn-images.dzcdn.net/r.jpg" }] } });
    const tm = vi.fn(async () => [hit({ id: "K1", name: "Radiohead", source: "ticketmaster", kind: "artist" })]);
    const r = await suggestFollows({ query: "radiohe", category: "music", ticketmaster: tm, fetchImpl: asFetch(f) });
    expect(tm).toHaveBeenCalledWith("radiohe");
    expect(r).toEqual([{ id: "K1", name: "Radiohead", imageUrl: "https://cdn-images.dzcdn.net/r.jpg", subtitle: "Artista · 4,1\u00a0Mln fan", kind: "artist", source: "deezer", fans: 4_100_000 }]);
  });
  it("una fonte che fallisce o un Ticketmaster che lancia non rompono il resto", async () => {
    const f = route({ "api.deezer.com": { data: [{ id: 1, name: "Muse", nb_fan: 9_000 }] } });
    const tm = vi.fn(async () => {
      throw new Error("boom");
    });
    expect((await suggestFollows({ query: "muse", category: "music", ticketmaster: tm, fetchImpl: asFetch(f) })).map((h) => h.name)).toEqual(["Muse"]);
    const down = vi.fn(async () => {
      throw new Error("net");
    });
    expect(await suggestFollows({ query: "muse", category: "music", fetchImpl: asFetch(down) })).toEqual([]);
  });
  it("sport: squadre, giocatori e Wikipedia (filtrata) sempre in parallelo", async () => {
    const teams = { teams: ["A", "B", "C"].map((n) => ({ idTeam: n, strTeam: `Inter ${n}`, strSport: "Soccer", strLeague: "L" })) };
    const f = route({ searchteams: teams, searchplayers: { player: null }, "wikipedia.org": { pages: [] } });
    const r = await suggestFollows({ query: "inter", category: "sport", fetchImpl: asFetch(f) });
    expect(r).toHaveLength(3);
    expect(f.mock.calls.some((c) => String(c[0]).includes("wikipedia"))).toBe(true);

    const few = route({
      searchteams: { teams: null },
      searchplayers: { player: null },
      "wikipedia.org": { pages: [{ key: "i", title: "Inter", description: "società calcistica", thumbnail: { url: "//upload.wikimedia.org/x/60px-i.png" } }] },
    });
    const r2 = await suggestFollows({ query: "inter", category: "sport", fetchImpl: asFetch(few) });
    expect(r2).toMatchObject([{ name: "Inter", kind: "team", source: "wikipedia" }]);
  });
  it("arti e cinema: Wikipedia, mai Deezer", async () => {
    const f = route({ "wikipedia.org": { pages: [{ key: "z", title: "Zelig", description: "programma" }] } });
    expect((await suggestFollows({ query: "zelig", category: "arts", fetchImpl: asFetch(f) })).map((h) => h.name)).toEqual(["Zelig"]);
    expect(f.mock.calls.every((c) => String(c[0]).includes("wikipedia"))).toBe(true);
  });
});
