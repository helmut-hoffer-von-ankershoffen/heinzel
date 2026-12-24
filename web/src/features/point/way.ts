/** Where a press on an issue goes: a web address outside, a path of this app inside; a tracker's own notation: nowhere. */
export function wayTo(url: string): { href: string } | { to: string } | null {
  if (/^https?:\/\//i.test(url)) return { href: url };
  // The browser drops a tab or a line break and reads a backslash as a slash: "/\t/host" would lead outside.
  return /^\/(?!\/)/.test(url) && !/[\s\\]/.test(url) ? { to: url } : null;
}
