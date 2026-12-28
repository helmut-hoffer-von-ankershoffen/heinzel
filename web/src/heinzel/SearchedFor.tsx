// What an answer searched the web for, and who did (ADR 0213, 0226): the exact words, never what was found, for nobody
// may keep that. And the pages it read, each with a way there (ADR 0241). The words are the Heinzel's, the sentence is hz's.
import { ExternalLink, KeyRound } from "lucide-react";
import type { SchemaPageRead, SchemaSearched } from "@/api/client";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";

/** `why` and `instead` are what is still to be said of them; `failed`: nobody searched. */
function line({ words, goes_to, found, why, instead }: SchemaSearched, failed: boolean): string {
  const said = { words: seen(words), who: seen(goes_to) };
  if (why) return t("data.searchedNot", { words: said.words, why: seen(why) });
  if (failed) return t("data.searchedNotAgain", { words: said.words });
  const who = instead ? t("data.searchedInstead", { ...said, why: seen(instead) }) : t("data.searched", said);
  return found === 0 ? t("data.searchedNothing", { said: who }) : who;
}

function said({ why, saved }: SchemaPageRead): string {
  if (why) return t("data.readNot", { why: seen(why) });
  return saved ? t("data.readSaved", { name: seen(saved) }) : t("data.read");
}

function siteOf(address: string): string {
  return URL.canParse(address) ? new URL(address).hostname : address;
}

/** Each reason once below an answer, however many searches heard it. */
function once(searched: readonly SchemaSearched[]): { one: SchemaSearched; text: string; reasons: string }[] {
  const told = new Set<string>();
  return searched.map((one) => {
    const fresh = (one.why || one.instead).split(". ").filter((each) => each !== "" && !told.has(each));
    for (const each of fresh) told.add(each);
    const reasons = fresh.join(". ");
    const still = { ...one, why: one.why && reasons, instead: one.instead && reasons };
    return { one, text: line(still, one.why !== ""), reasons };
  });
}

/** hz's own words for what another key or plan can mend, as `_search_service.py` says them; a limit or a silence is not
 * among them. */
const KEY_REASONS = [
  "it has no key yet",
  "it did not take your key",
  "your plan there does not include this search",
  "it refused this search",
];

/** `mend`: the search service and the way to its key, below the first reason the key can be the cause of. */
export function SearchedFor({
  searched,
  read = [],
  mend,
}: {
  searched: readonly SchemaSearched[];
  read?: readonly SchemaPageRead[];
  mend?: { service: string; to: string } | undefined;
}) {
  if (searched.length + read.length === 0) return null;
  const lines = once(searched);
  const mendAt = mend
    ? lines.findIndex(({ reasons }) =>
        KEY_REASONS.some((each) => `. ${reasons}. `.includes(`. ${mend.service}: ${each}. `)),
      )
    : -1;
  return (
    <ul className="mt-1 flex min-w-0 flex-col gap-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">
      {lines.map(({ text }, at) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the same words may be searched for twice, and none moves.
        <li key={at}>
          {text}
          {mend && at === mendAt && (
            <PaneActions words="all" className="my-1 border-t-0 p-0">
              <PaneAction icon={KeyRound} to={mend.to} className="min-h-11">
                {t("data.searchedMend", { service: seen(mend.service) })}
              </PaneAction>
            </PaneActions>
          )}
        </li>
      ))}
      {read.map((page, at) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: one address may be read twice, and none moves.
        <li key={`read-${at}`} className="flex min-w-0 items-center gap-1">
          <span className="min-w-0">
            {said(page)} {seen(page.address)}
          </span>
          <PaneAction ghost icon={ExternalLink} href={page.address}>
            {t("data.readOpen", { site: seen(siteOf(page.address)) })}
          </PaneAction>
        </li>
      ))}
    </ul>
  );
}
