/** Where a press on an issue goes: a web address outside, a path of this app inside; a tracker's own notation: nowhere. */
export function wayTo(url: string): { href: string } | { to: string } | null {
  if (/^https?:\/\//i.test(url)) return { href: url };
  return /^\/(?![/\\])/.test(url) ? { to: url } : null;
}
