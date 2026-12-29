// What an answer searched the web for, and who did (ADR 0213, 0226): the exact words, never what was found, for nobody
// may keep that. And the pages it read, each with a way there (ADR 0241). The words are the Heinzel's, the sentence is hz's.
import { ExternalLink } from "lucide-react";
import type { SchemaPageRead, SchemaSearched } from "@/api/client";
import { PaneAction } from "@/components/PaneActions";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";

function line({ words, goes_to, found, why, instead }: SchemaSearched): string {
  const said = { words: seen(words), who: seen(goes_to) };
  if (why) return t("data.searchedNot", { words: said.words, why: seen(why) });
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

export function SearchedFor({
  searched,
  read = [],
}: {
  searched: readonly SchemaSearched[];
  read?: readonly SchemaPageRead[];
}) {
  if (searched.length + read.length === 0) return null;
  return (
    <ul className="mt-1 flex min-w-0 flex-col gap-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">
      {searched.map((one, at) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: the same words may be searched for twice, and none moves.
        <li key={at}>{line(one)}</li>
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
