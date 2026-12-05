/** What follows a path in a source: its subdirectory and the commit installed, both optional. */
const AFTER_PATH = /(#subdirectory=.*?)?( \(commit [0-9a-f]+\))?$/;

/** A source as the app shows it. Of a path on this machine only the last folder shows, so no screen, screenshot or
 *  copied report carries a home folder or a user name; the command line shows the whole path. */
export function shownSource(source: string): string {
  const url = source.replace(/^git\+/, "");
  if (!/^(file:|[/~])/i.test(url)) return url;
  const after = AFTER_PATH.exec(url)?.[0] ?? "";
  const path = url.slice(0, url.length - after.length).replace(/\/+$/, "");
  return `…/${path.slice(path.lastIndexOf("/") + 1)}${after}`;
}
