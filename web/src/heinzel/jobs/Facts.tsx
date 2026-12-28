// The plain lines of a card about a Heinzel: a small sign and a sentence each. They are text, not buttons, so the sign
// has the text's own tone and nothing answers to the pointer.
import {
  Blocks,
  CalendarDays,
  FileText,
  Folder,
  ListTodo,
  type LucideIcon,
  Mail,
  Send,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import type { ReactNode } from "react";
import { useNavigate } from "react-router";
import { requestMenuAction } from "@/about/menu";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { CONNECTORS, displayName } from "@/layout/settingsSections";
import { cn } from "@/lib/utils";
import { accessWords, nameOf, onlyReads, placeIn } from "./access";
import { PlaceWords } from "./PlaceWords";
import { useCalendars } from "./queries";
import { useReader } from "./thisHz";
import type { Access, DataKind, May, Source } from "./types";
import { together } from "./when";
import { seen } from "./words";

const DATA_ICON: Record<DataKind, LucideIcon> = {
  mail: Mail,
  calendar: CalendarDays,
  "work-items": ListTodo,
  documents: FileText,
};
export const accessIcon = (may: May): LucideIcon =>
  may.kind === "read" ? DATA_ICON[may.data] : may.kind === "folder" ? Folder : Blocks;

export function Fact({ icon: Icon, tone, children }: { icon: LucideIcon; tone?: string; children: ReactNode }) {
  return (
    <li className={cn("flex items-start gap-2.5", tone)}>
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0 [overflow-wrap:anywhere]">{children}</span>
    </li>
  );
}

/** How many calendars stand there by name; a long list hides the one a person looks for. */
const NAMED = 5;
function named(titles: readonly string[]): string {
  const more = titles.length - NAMED;
  const shown = more > 1 ? [...titles.slice(0, NAMED), t("jobs.access.more", { count: more })] : titles;
  return together(shown.map(seen));
}

const providerName = (provider: string) => seen(displayName(provider));

type SourceProps = { may: May; home?: string; source?: Source };

export const sourceOf = (may: May, sources: readonly Source[]) =>
  may.kind === "read" ? sources.find(({ data }) => data === may.data) : undefined;

/** Where it reads from, what it leaves out, and what is wrong today. Calendars stand there by name, so a person sees that
 * the family's is among them, or that they once switched it off. */
function useSource({ may, source }: SourceProps): { from: string; without: string; wrong: string } {
  const isCalendar = nameOf(may) === "calendar";
  const { data } = useCalendars(isCalendar);
  // The answer stands in the cache for every row, and it is only about this one.
  const { read = [], switched_off = [], problem = "", sources_note = "" } = (isCalendar && data) || {};
  const unread = source?.problem || problem || "";
  const names = named(read);
  // Several connectors, and several accounts of one, may be read at once: a yes is a yes to each, so each is named, also
  // while one can't be read.
  const accounts = source?.accounts ?? [];
  const connectors = source?.provider
    ? together(accounts.length ? accounts.map(seen) : [source.provider, ...(source.beside ?? [])].map(providerName))
    : "";
  const off = switched_off.length ? t("jobs.access.off", { names: named(switched_off) }) : "";
  const others = source?.others.length
    ? t("jobs.access.others", { names: named(source.others.map((other) => displayName(other))) })
    : "";
  return {
    from: names || (unread ? "" : connectors),
    without: off + others,
    wrong: unread || source?.partly || sources_note || "",
  };
}

function SourceFact(props: SourceProps) {
  const { from, without, wrong } = useSource(props);
  const reads = accessWords(props.may, props.home);
  return (
    <>
      <Fact icon={accessIcon(props.may)}>
        {from ? t("jobs.access.from", { reads, from }) : reads}
        {without}
      </Fact>
      {wrong && (
        <Fact icon={TriangleAlert} tone="text-warn">
          {seen(wrong)}
        </Fact>
      )}
    </>
  );
}

/** The same in small print, below the words of a list that has its own. */
export function SourceNote(props: SourceProps) {
  const { from, without, wrong } = useSource(props);
  return (
    <>
      {(from || without) && (
        <span className="block text-xs text-muted-foreground">
          {from}
          {from ? without : without.replace(/^\. /, "")}
        </span>
      )}
      {wrong && <span className="block text-xs text-warn">{seen(wrong)}</span>}
    </>
  );
}

type MayFactsProps = { may: Access["may"]; home?: string; sources: readonly Source[]; has?: Access };

/** One line for each thing it may use, with whatever keeps it from being read today; `has` is what it had until now,
 * where a new yes is asked for. */
export const MayFacts = ({ may, home, sources, has }: MayFactsProps) =>
  may.map((one) =>
    one.kind === "tools" ? (
      <Fact key={nameOf(one)} icon={accessIcon(one)}>
        <PlaceWords may={one} before={placeIn(has, one)} />
      </Fact>
    ) : (
      <SourceFact key={nameOf(one)} may={one} home={home} source={sourceOf(one, sources)} />
    ),
  );

/** What helps while something keeps it from being read: where a mailbox or a calendar is connected, or an update when
 * the connector can't list the calendars yet. */
export function ConnectButton({ may, sources }: { may: Access["may"]; sources: readonly Source[] }) {
  const navigate = useNavigate();
  const settings = useSettingsTarget(CONNECTORS);
  const { data } = useCalendars(may.some((one) => nameOf(one) === "calendar"));
  const mayUpdate = data?.sources_note && may.some((one) => nameOf(one) === "calendar");
  return (
    <>
      {may.some((one) => sourceOf(one, sources)?.problem || sourceOf(one, sources)?.partly) && (
        <Button type="button" data-pane-action onClick={() => void navigate(settings)}>
          {t("jobs.access.connect")}
        </Button>
      )}
      {mayUpdate && (
        <Button type="button" data-pane-action onClick={() => requestMenuAction("updates")}>
          {t("updates.check")}
        </Button>
      )}
    </>
  );
}

/** What the access means: that it only reads, where that is so, and always who gets what it reads. */
export function ReadsFact({ access }: { access: Access }) {
  const ai = useReader();
  if (access.may.length === 0) return null;
  // By its name, so nobody has to ask what "it" is; whoever works in a folder reads more than has a name here.
  const read = access.may.flatMap((one) => (one.kind === "read" ? [t(`jobs.may.kind.${one.data}`)] : []));
  const what =
    read.length === access.may.length ? t("jobs.new.textOf", { what: together(read) }) : t("jobs.new.whatReads");
  return (
    <>
      {onlyReads(access) && <Fact icon={ShieldCheck}>{t("jobs.new.onlyReads")}</Fact>}
      <Fact icon={Send}>{t("jobs.new.goesTo", { what, ai })}</Fact>
    </>
  );
}
