// What a sign-in asks the vendor for, in a person's words: "Files and calendar, read only".
import type { SchemaGrant, SchemaGrantStatus } from "@/api/client";
import { t } from "@/i18n";

const names = new Intl.ListFormat("en-GB", { type: "conjunction" });

/** What a grant is about: its capability in a person's word, or what the connector calls the grant itself. */
function thing({ capability, title }: SchemaGrant): string {
  if (!capability) return title;
  return capability === "documents" ? t("signIn.asks.documents") : capability.replaceAll("-", " ");
}

const each = (grants: readonly SchemaGrant[]) => [...new Set(grants.map(thing))];
const writes = ({ modes }: SchemaGrant) => modes?.includes("write") === true;

/** The things `grants` are about, as a list in a sentence; empty when there are none. */
export const thingsOf = (grants: readonly SchemaGrant[]) => names.format(each(grants));

/** The line for `grants`; empty when there are none. */
export function asksInWords(grants: readonly SchemaGrant[]): string {
  const listed = thingsOf(grants);
  if (!listed) return "";
  const changed = grants.filter(writes);
  const words = { things: `${listed.charAt(0).toUpperCase()}${listed.slice(1)}`, changes: thingsOf(changed) };
  if (!changed.length) return t("signIn.asks.read", words);
  return t(each(changed).length === each(grants).length ? "signIn.asks.write" : "signIn.asks.some", words);
}

/**
 * What to let the person choose first, when neither hz nor the vendor knows what they allowed before: `read` is what
 * hz would ask for by itself, `change` that and changing the same things; `left` is what neither of the two asks for,
 * so that nobody loses it unnoticed. None when there is nothing to choose.
 */
export function firstChoice(grants: readonly SchemaGrantStatus[], asks: readonly string[]) {
  const read = grants.filter(({ grant }) => asks.includes(grant.id)).map(({ grant }) => grant);
  const about = new Set(read.map(thing));
  const unknown = grants.filter(({ grant, state }) => state === "unknown" && !asks.includes(grant.id));
  const more = unknown.map(({ grant }) => grant).filter((grant) => writes(grant) && about.has(thing(grant)));
  if (!read.length || !more.length) return null;
  const left = unknown.map(({ grant }) => grant).filter((grant) => !about.has(thing(grant)));
  return { read, change: [...read, ...more], left };
}
