// The connectors behind the plus: what works stands first, for here one wants to use one. A press on it picks it for the
// next message; what doesn't work yet has its one button. The rows are those of the side panel and of Settings.
import { ChevronDown, ChevronRight, Plus, Settings2 } from "lucide-react";
import { type ReactNode, type RefObject, useEffect, useEffectEvent, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { SearchField } from "@/components/ui/search-field";
import { AccountLine } from "@/heinzel/places/AccountLine";
import { PlaceRow } from "@/heinzel/places/PlaceRow";
import {
  checking,
  found,
  grouped,
  isOff,
  SEARCH_FROM,
  type ToolPlace,
  usable,
  useToolPlaces,
} from "@/heinzel/places/places";
import { t } from "@/i18n";
import { CONNECTORS } from "@/layout/settingsSections";
import { cn } from "@/lib/utils";
import { SearchKeyLine } from "./SearchKeyLine";

type Group = keyof ReturnType<typeof grouped>;
const LINE = "h-11 w-full justify-start gap-3 px-3 text-sm font-normal [&_svg]:size-5 [&_svg]:text-icon";

export function ConnectorList({
  sessionId,
  picked,
  search,
  back,
  onPick,
  onConnected,
  onLeave,
}: {
  sessionId: string;
  picked: string | undefined;
  search: RefObject<HTMLInputElement | null>;
  /** On a phone: the title that leads back. */
  back?: ReactNode;
  onPick: (place: ToolPlace) => void;
  /** One that was pressed here is there. */
  onConnected: (place: ToolPlace) => void;
  /** Another page opens. */
  onLeave: () => void;
}) {
  const navigate = useNavigate();
  const settings = useSettingsTarget(CONNECTORS);
  const { data, isError, refetch } = useToolPlaces(sessionId);
  const [words, setWords] = useState("");
  const [all, setAll] = useState(false);
  const restId = useId();
  // Each row keeps the place it had when the list opened, so that none jumps away from under the finger.
  const [asked] = useState(() => new Set<string>());
  const [stands] = useState(() => new Map<string, { group: Group; at: number }>());
  // What is connected stands together, on or off; what still has a button Connect comes after it.
  // One that hz still asks finds its place once it has answered.
  for (const [group, some] of Object.entries(grouped(data?.places ?? [])) as [Group, ToolPlace[]][])
    for (const place of some)
      if (!stands.has(place.place) || asked.delete(place.place)) {
        if (checking(place)) asked.add(place.place);
        stands.set(place.place, {
          group: isOff(place) ? "usable" : group,
          at: stands.get(place.place)?.at ?? stands.size,
        });
      }
  const pressed = useRef(new Set<string>());
  const connected = useEffectEvent(onConnected);
  useEffect(() => {
    const there = data?.places.find((place) => pressed.current.has(place.place) && usable(place));
    if (!there) return;
    pressed.current.clear();
    connected(there);
  }, [data]);
  const places = data?.places ?? [];
  const shown = found(places, words).toSorted(
    (a, b) => (stands.get(a.place)?.at ?? 0) - (stands.get(b.place)?.at ?? 0),
  );
  const [works, open, rest] = (["usable", "open", "rest"] as const).map((group) =>
    shown.filter(({ place }) => stands.get(place)?.group === group),
  ) as [ToolPlace[], ToolPlace[], ToolPlace[]];
  const rows = (some: ToolPlace[]) =>
    some.map((place) => (
      <li key={place.place} data-row={place.place}>
        <PlaceRow
          place={place}
          here={data?.here}
          machine={data?.machine}
          count
          session={sessionId}
          onPick={() => onPick(place)}
          onConnect={() => pressed.current.add(place.place)}
          picked={place.place === picked}
        />
      </li>
    ));
  const manage = (another: boolean) => () => {
    onLeave();
    const section = `settings=${CONNECTORS}`;
    navigate(another ? settings.replace(section, `${section}&connect=new`) : settings);
  };
  return (
    <>
      {/* The way back and the search stay while the list moves below them. */}
      <div className="-mx-1.5 -mt-1.5 sticky -top-1.5 z-1 bg-popover px-1.5 pt-1.5">
        {back}
        {places.length >= SEARCH_FROM && (
          <SearchField
            ref={search}
            label={t("add.con.search")}
            placeholder={t("add.con.search")}
            className="mx-1.5 mb-1.5"
            value={words}
            onChange={(event) => setWords(event.target.value)}
          />
        )}
      </div>
      {isError ? (
        <div className="flex items-center gap-2 px-2 py-1.5 text-sm">
          <p role="alert" className="flex-1">
            {t("places.unread")}
          </p>
          <Button type="button" className="h-8 pointer-coarse:h-11" onClick={() => void refetch()}>
            {t("places.again")}
          </Button>
        </div>
      ) : (
        <>
          {!words && (
            <div className="px-2 pb-1.5 empty:hidden">
              <AccountLine account={data?.account} />
            </div>
          )}
          <ul>{rows(works)}</ul>
        </>
      )}
      {open.length > 0 && (
        <>
          <p className={cn("px-2 pt-2 pb-1 text-muted-foreground text-xs", !works.length && "pt-0")}>
            {t("add.con.open")}
          </p>
          <ul>{rows(open)}</ul>
        </>
      )}
      {words && !works.length && !open.length && !rest.length && (
        <p role="status" className="px-2 py-3 text-muted-foreground text-sm">
          {t("add.con.none")}
        </p>
      )}
      {rest.length > 0 && (
        <>
          <Button
            type="button"
            variant="ghost"
            className="h-9 w-full justify-start gap-1.5 px-2 font-normal text-muted-foreground text-xs pointer-coarse:h-11"
            aria-expanded={all || words !== ""}
            aria-controls={restId}
            onClick={() => setAll((shown) => !shown)}
          >
            {all || words ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />}
            {t("add.con.rest", { count: rest.length })}
          </Button>
          <ul id={restId}>{(all || words !== "") && rows(rest)}</ul>
        </>
      )}
      <hr className="my-1.5 border-border" />
      <div>
        <SearchKeyLine words={words} none={words !== "" && !shown.length} className={LINE} onLeave={onLeave} />
        <Button type="button" variant="ghost" className={LINE} onClick={manage(true)}>
          <Plus aria-hidden />
          {t("add.con.another")}
        </Button>
        <Button type="button" variant="ghost" className={LINE} onClick={manage(false)}>
          <Settings2 aria-hidden />
          {t("add.con.manage")}
        </Button>
        {data && !data.here && data.machine && (
          <p className="px-3 pt-1 pb-1.5 text-muted-foreground text-xs">
            {t("add.con.where", { machine: data.machine })}
          </p>
        )}
      </div>
    </>
  );
}
