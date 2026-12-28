// What Settings says of a connector under its row: when it was used and what went wrong last, what hz already has another
// way, and, one press away, whose it is and which Heinzels may use it in their jobs. The row's switch is for all of them.
import { TriangleAlert } from "lucide-react";
import { useId, useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { MoreLine } from "@/components/ui/nav-row";
import { JobsSwitch } from "@/heinzel/places/JobsSwitch";
import { type ToolPlace, usable, useToolPlaces } from "@/heinzel/places/places";
import { t } from "@/i18n";
import { dayHeading, timeOfDay } from "@/lib/dayTime";

const FROM = {
  known: "connectors.from.known",
  claude: "connectors.from.claude",
  codex: "connectors.from.codex",
  added: "connectors.from.added",
  account: "connectors.from.account",
} as const;

/** "Today, 08:41". */
const moment = (at: string) => `${dayHeading(at)}, ${timeOfDay(at)}`;

/** One Heinzel and whether it may use the connector in its jobs; its own list of connectors says so. */
function HeinzelMay({ place, sessionId, name }: { place: string; sessionId: string; name: string }) {
  const { data } = useToolPlaces(sessionId);
  const own = data?.places.find((one) => one.place === place);
  return own ? <JobsSwitch place={own} sessionId={sessionId} heinzel={name} brief /> : null;
}

function Who({ place }: { place: ToolPlace }) {
  const sessions = (useHeinzelSessions(true).data?.sessions ?? []).filter(({ state }) => state !== "retired");
  if (!usable(place) || place.yes_as === null || sessions.length === 0) return null;
  return (
    <div>
      <p className="text-xs text-muted-foreground">{t("connectors.who")}</p>
      <ul>
        {sessions.map(({ session_id, name }) => (
          <li key={session_id}>
            <HeinzelMay place={place.place} sessionId={session_id} name={name} />
          </li>
        ))}
      </ul>
    </div>
  );
}

export function PlaceDetails({ place, already }: Readonly<{ place: ToolPlace; already: string }>) {
  const [open, setOpen] = useState(false);
  const more = useId();
  const { last_fault: fault, last_used: used, since, account, name } = place;
  return (
    <div className="flex flex-col gap-1 pr-2 pb-2 pl-14 text-xs text-muted-foreground">
      {fault && !place.needs_files && (
        <p className="flex items-start gap-1.5 text-warn">
          <TriangleAlert aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          <span className="[overflow-wrap:anywhere]">
            {t("connectors.fault", { fault: fault.text, at: moment(fault.at) })}
          </span>
        </p>
      )}
      {already && <p>{already}</p>}
      <div className="flex flex-wrap items-center gap-x-2.5">
        {place.tools !== null && (
          <span>{t(place.tools === 1 ? "room.tool" : "room.tools", { count: place.tools })}</span>
        )}
        {used && <span>{t("connectors.used", { at: moment(used) })}</span>}
        <MoreLine
          open={open}
          aria-controls={more}
          aria-label={t("connectors.detailsOf", { name })}
          onClick={() => setOpen((was) => !was)}
          className="pointer-coarse:-my-2.5"
        >
          {t("connectors.details")}
        </MoreLine>
      </div>
      <div id={more}>
        {open && (
          <div className="flex flex-col gap-2 rounded-lg bg-muted/60 p-3 text-foreground">
            {since && (
              <p className="text-xs">
                {t(account ? "connectors.sinceAs" : "connectors.since", { account, at: moment(since) })}
              </p>
            )}
            <p className="flex flex-wrap items-center gap-2 text-xs">
              <span className="min-w-0 flex-1">{t(FROM[place.source])}</span>
              {/* For whoever looks for the word. */}
              <span className="rounded border border-border px-1 text-muted-foreground">MCP</span>
            </p>
            <Who place={place} />
          </div>
        )}
      </div>
    </div>
  );
}
