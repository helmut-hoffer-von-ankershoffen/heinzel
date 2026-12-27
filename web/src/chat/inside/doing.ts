// What a Heinzel does right now, as somebody beside it would say it: "Looks at your calendar". hz's own title of each
// step is an order ("Show your calendar"); the first word becomes what it does, everything after it stays.
import type { Work } from "@/chat/WorkingLine";
import { t } from "@/i18n";

const DOES: Record<string, string> = {
  Add: "Adds",
  Ask: "Asks",
  Check: "Checks",
  Compare: "Compares",
  Create: "Makes",
  Draft: "Drafts",
  Explain: "Works out",
  Find: "Looks for",
  Get: "Looks up",
  List: "Goes through",
  Look: "Looks",
  Open: "Opens",
  Prepare: "Prepares",
  Read: "Reads",
  Save: "Saves",
  Search: "Searches",
  Send: "Sends",
  Set: "Sets",
  Show: "Looks at",
  Suggest: "Suggests",
  Tell: "Tells",
  Update: "Updates",
  Use: "Uses",
  Write: "Writes",
};

/** "Show your calendar" as "Looks at your calendar"; a title that begins otherwise stays as it is. */
export function doesNow(title: string): string {
  const [first = "", ...rest] = title.split(" ");
  const does = Object.hasOwn(DOES, first) ? DOES[first] : undefined;
  return does ? [does, ...rest].join(" ") : title;
}

/** The message is still on its way: the Heinzel does nothing yet. */
export const isSending = (work: Work | null): boolean => work?.title === t("durable.status.sending");

/** One line about a running answer. */
export function doingWords(work: Work | null, stopping = false): string {
  if (stopping) return t("chat.stopping");
  if (work?.behind) return t("inside.finishes");
  if (work?.writing) return t("inside.writes");
  return work?.title ? doesNow(work.title) : t("inside.thinks");
}
