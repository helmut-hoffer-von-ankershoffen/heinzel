// What the header's refresh button says on hover: what is being read, or what could not be read and why.
import type { Query } from "@tanstack/react-query";
import { timedOut } from "@/api/deadline";
import { t } from "@/i18n";

type View = { id: string; title: string };
const SHOWN = 3;

/** A view's own title; else the query's words, such as "org calendar". */
function readName(key: readonly unknown[], views: readonly View[]): string {
  if (key[0] === "view-data" || key[0] === "view-factory")
    return views.find((view) => view.id === key[1])?.title || String(key[1]);
  return key
    .filter((part) => typeof part === "string")
    .slice(0, 2)
    .join(" ");
}

function names(reads: readonly Query[], views: readonly View[]): string {
  const all = [...new Set(reads.map((query) => readName(query.queryKey, views)))];
  const more = all.length > SHOWN ? ` +${all.length - SHOWN}` : "";
  return `${all.slice(0, SHOWN).join(", ")}${more}`;
}

export function refreshTooltip(pending: readonly Query[], failed: readonly Query[], views: readonly View[] = []) {
  if (pending.length) return `${t("top.refreshing")} ${names(pending, views)}`;
  const error = failed[0]?.state.error;
  if (!error) return t("top.refresh");
  const why = timedOut(error) ? t("top.noAnswer") : error.message;
  return `${t("top.refreshFailed")}: ${names(failed, views)} (${why})`;
}
