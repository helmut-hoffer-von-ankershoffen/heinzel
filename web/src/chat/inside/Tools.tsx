// "What it can use", by place: your calendars, your mail, the web, then your connectors with the rows of Settings and of
// the plus. A press on a line shows the single things; with hundreds of them, a field finds the place.
import {
  AppWindow,
  Bot,
  CalendarDays,
  FileText,
  Globe,
  ListTodo,
  type LucideIcon,
  Mail,
  MessagesSquare,
  Puzzle,
  Users,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { useDataRights, useTakeBackData } from "@/api/queries";
import type { SchemaChatToolPlace } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { SearchField } from "@/components/ui/search-field";
import { found, useToolPlaces } from "@/heinzel/places/places";
import { type MessageKey, t } from "@/i18n";
import { NotYet, Row } from "./Block";
import { Connectors } from "./Connectors";
import { useChatTools } from "./facts";

const PLACES: Record<string, LucideIcon> = {
  calendar: CalendarDays,
  mail: Mail,
  "work-items": ListTodo,
  documents: FileText,
  messages: MessagesSquare,
  browser: Globe,
  heinzels: Bot,
  team: Users,
  hz: AppWindow,
};
const ORDER = Object.keys(PLACES);
/** So many single things stand there at once; a press brings the others. */
const MANY = 12;
/** From so many lines on, a field finds one. */
const SEARCH_FROM = 12;

const known = (place: string) => Object.hasOwn(PLACES, place);
const titleOf = ({ place, title }: SchemaChatToolPlace): string =>
  known(place)
    ? t(`inside.place.${place}` as MessageKey)
    : (title ?? place).replace(/^./, (first) => first.toUpperCase());

/** The single things of one open place, a dozen at first. */
export function Things({ sessionId, place, find = "" }: { sessionId: string; place: string; find?: string }) {
  const [all, setAll] = useState(false);
  const read = useChatTools(sessionId, place);
  const tools = read.data?.places.find((each) => each.place === place)?.tools;
  if (!tools) return <NotYet read={read} failed={t("inside.failed")} />;
  if (tools.length === 0) return <p className="text-xs text-muted-foreground">{t("inside.tools.away")}</p>;
  const found = tools.filter(({ title }) => title.toLowerCase().includes(find));
  const wanted = found.length > 0 ? found : tools;
  const shown = all ? wanted : wanted.slice(0, MANY);
  return (
    <>
      <ul className="flex flex-col gap-1.5 text-xs text-muted-foreground">
        {shown.map(({ title, does }, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: two tools of a server may be called the same
          <li key={index} className="[overflow-wrap:anywhere]">
            {title}
            {does === "asks" && ` · ${t("inside.tools.asks")}`}
          </li>
        ))}
      </ul>
      {shown.length < wanted.length && (
        <Button type="button" data-pane-action size="sm" className="self-start" onClick={() => setAll(true)}>
          {t("inside.tools.more", { count: wanted.length })}
        </Button>
      )}
    </>
  );
}

function Place({
  sessionId,
  item,
  find,
  note,
  children,
}: {
  sessionId: string;
  item: SchemaChatToolPlace;
  find: string;
  note: string | undefined;
  children?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <li className="flex flex-col">
      <Row
        icon={PLACES[item.place] ?? Puzzle}
        title={titleOf(item)}
        note={note}
        expanded={open}
        onClick={() => setOpen((was) => !was)}
      />
      {open && (
        <div className="flex flex-col gap-2 pt-1 pb-3 pl-7">
          {children}
          <Things sessionId={sessionId} place={item.place} find={find} />
        </div>
      )}
    </li>
  );
}

type Props = { sessionId: string; name: string /** Another page opens. */; onLeave: () => void };

export function Tools({ sessionId, name, onLeave }: Readonly<Props>) {
  const read = useChatTools(sessionId);
  const connectors = useToolPlaces(sessionId);
  const rights = useDataRights(sessionId);
  const back = useTakeBackData(sessionId);
  const [typed, setTyped] = useState("");
  if (!read.data) return <NotYet read={read} failed={t("inside.failed")} />;
  const places = read.data.places.filter((item) => !item.connected);
  const find = typed.trim().toLowerCase();
  const rank = (item: SchemaChatToolPlace) => (known(item.place) ? ORDER.indexOf(item.place) : ORDER.length);
  const own = places
    .filter((item) => !find || titleOf(item).toLowerCase().includes(find))
    .sort((a, b) => rank(a) - rank(b));
  const all = connectors.data?.places ?? [];
  const always = (item: SchemaChatToolPlace) => rights.data?.allowed?.some(({ kind }) => kind === item.data) ?? false;
  const noteOf = (item: SchemaChatToolPlace) => {
    if (item.data && item.does === "reads") return t(always(item) ? "inside.tools.always" : "inside.tools.asksFirst");
    if (item.data && item.does === "asks" && !always(item)) return t("inside.tools.asksBoth");
    return item.does ? t(`inside.tools.${item.does}`) : undefined;
  };
  return (
    <>
      {places.length + all.length >= SEARCH_FROM && (
        <SearchField
          label={t("inside.tools.find")}
          placeholder={t("inside.tools.find")}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          className="min-h-11"
        />
      )}
      {back.isError && (
        <p role="alert" className="text-sm">
          {t("inside.tools.askAgainFailed")}
        </p>
      )}
      {own.length > 0 && (
        <ul className="flex flex-col">
          {own.map((item) => (
            <Place key={item.place} sessionId={sessionId} item={item} find={find} note={noteOf(item)}>
              {item.data && always(item) && (
                <Button
                  type="button"
                  data-pane-action
                  size="sm"
                  className="self-start"
                  disabled={back.isPending}
                  onClick={() => item.data && back.mutate(item.data)}
                >
                  {t("inside.tools.askAgain")}
                </Button>
              )}
            </Place>
          ))}
        </ul>
      )}
      <Connectors read={connectors} sessionId={sessionId} name={name} find={find} onLeave={onLeave} />
      {find && own.length + found(all, find).length === 0 && (
        <p role="status" className="text-sm text-muted-foreground">
          {t("inside.tools.none")}
        </p>
      )}
    </>
  );
}
