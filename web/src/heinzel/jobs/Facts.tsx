// The plain lines of a card about a Heinzel: a small sign and a sentence each. They are text, not buttons, so the sign
// has the text's own tone and nothing answers to the pointer.
import { CalendarDays, FileText, Folder, ListTodo, type LucideIcon, Mail, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { t } from "@/i18n";
import { accessWords, nameOf, onlyReads } from "./access";
import type { Access, DataKind, May } from "./types";

const DATA_ICON: Record<DataKind, LucideIcon> = {
  mail: Mail,
  calendar: CalendarDays,
  "work-items": ListTodo,
  documents: FileText,
};
export const accessIcon = (may: May): LucideIcon => (may.kind === "read" ? DATA_ICON[may.data] : Folder);

export function Fact({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <li className="flex items-start gap-2.5">
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </li>
  );
}

/** One line for each thing it may use. */
export const MayFacts = ({ may, home }: { may: Access["may"]; home?: string }) =>
  may.map((one) => (
    <Fact key={nameOf(one)} icon={accessIcon(one)}>
      {accessWords(one, home)}
    </Fact>
  ));

/** What reading alone means; nothing where a Heinzel may do more than read. */
export const ReadsFact = ({ access }: { access: Access }) =>
  onlyReads(access) && <Fact icon={ShieldCheck}>{t("jobs.new.onlyReads")}</Fact>;
