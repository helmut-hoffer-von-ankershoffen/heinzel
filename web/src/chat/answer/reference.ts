// How an answer names a picture from the web that hz keeps for its chat (ADR 0257): `picture:f-k3m9xq/1280x653`.
const PICTURE = /^picture:(f-[a-z0-9]{6})\/([1-9]\d{0,4})x([1-9]\d{0,4})$/;

export type Reference = { file: string; width: number; height: number };

export function referenceOf(src: unknown): Reference | null {
  const found = typeof src === "string" ? PICTURE.exec(src) : null;
  return found ? { file: found[1] as string, width: Number(found[2]), height: Number(found[3]) } : null;
}

/** Where a picture is from, if it is a page in the web. */
export function sourceOf(said: string | null | undefined): URL | null {
  const url = said && URL.canParse(said) ? new URL(said) : null;
  return url && /^https?:$/.test(url.protocol) ? url : null;
}

const NAMES: Record<string, string> = { "commons.wikimedia.org": "Wikimedia Commons", "wikipedia.org": "Wikipedia" };
/** The site as people know it. */
export function siteOf(source: URL): string {
  const host = source.hostname.replace(/^www\./, "");
  return NAMES[host] ?? (host.endsWith(".wikipedia.org") ? "Wikipedia" : host);
}
