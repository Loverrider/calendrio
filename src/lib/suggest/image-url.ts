/** Host da cui accettiamo immagini (Deezer, TheSportsDB, Wikimedia, Ticketmaster). */
const ALLOWED_HOSTS = ["dzcdn.net", "thesportsdb.com", "wikimedia.org", "ticketm.net"] as const;
const MAX_URL_LENGTH = 500;

/** Solo https, host consentito, massimo 500 caratteri: altrimenti null. Usata da fonti e schema. */
export function safeImageUrl(url: unknown): string | null {
  if (typeof url !== "string" || url.length === 0 || url.length > MAX_URL_LENGTH) return null;
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" || parsed.username || parsed.password) return null;
  const host = parsed.hostname.toLowerCase();
  return ALLOWED_HOSTS.some((d) => host === d || host.endsWith(`.${d}`)) ? url : null;
}
