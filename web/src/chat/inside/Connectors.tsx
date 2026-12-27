// The connectors of this Heinzel in its side panel: those that work, with their single things and the yes for its jobs;
// what a press can connect comes with all of them, and the page in Settings has the rest.
import { Settings2 } from "lucide-react";
import { useId, useState } from "react";
import { useNavigate } from "react-router";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { MoreLine } from "@/components/ui/nav-row";
import { JobsSwitch } from "@/heinzel/places/JobsSwitch";
import { PlaceRow } from "@/heinzel/places/PlaceRow";
import { found, type ToolPlace, usable, type useToolPlaces } from "@/heinzel/places/places";
import { t } from "@/i18n";
import { CONNECTORS } from "@/layout/settingsSections";
import { NotYet } from "./Block";
import { Things } from "./Tools";

/** So many of those that work stand there at once. */
const FEW = 5;

/** Under a row that works: what is there, and whether the Heinzel may use it when nobody watches. */
function Under({ place, sessionId, name }: { place: ToolPlace; sessionId: string; name: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!usable(place) || place.yes_as === null) return null;
  const words =
    place.tools === null
      ? t("inside.tools.what")
      : t(place.tools === 1 ? "room.tool" : "room.tools", { count: place.tools });
  return (
    <div className="pb-1 pl-14">
      <MoreLine
        open={open}
        aria-controls={id}
        aria-label={t("inside.tools.whatOf", { words, name: place.name })}
        onClick={() => setOpen((was) => !was)}
      >
        {words}
      </MoreLine>
      <div id={id} className="flex flex-col gap-2">
        {open && (
          <>
            <JobsSwitch place={place} sessionId={sessionId} heinzel={name} />
            <Things sessionId={sessionId} place={place.yes_as} />
          </>
        )}
      </div>
    </div>
  );
}

type Props = {
  read: ReturnType<typeof useToolPlaces>;
  sessionId: string;
  name: string;
  /** What was typed to find something, in small letters. */
  find: string;
  onLeave: () => void;
};

export function Connectors({ read, sessionId, name, find, onLeave }: Readonly<Props>) {
  const navigate = useNavigate();
  const settings = useSettingsTarget(CONNECTORS);
  const heading = useId();
  const [all, setAll] = useState(false);
  const { data } = read;
  const places = found(data?.places ?? [], find);
  // Those that work stand first, and one that is off in this chat keeps its place under the hand that switched it.
  const here = places.filter((place) => usable(place) || place.off_here);
  const every = [...here, ...places.filter((place) => !here.includes(place))];
  const shown = all || find ? every : here.filter((place, at) => at < FEW || place.off_here);
  if (find && every.length === 0) return null;
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-1">
      <h4 id={heading} className="text-xs text-muted-foreground">
        {t("places.title")}
      </h4>
      {data ? (
        <ul className="-mx-2">
          {shown.map((place) => (
            <li key={place.place}>
              <PlaceRow place={place} here={data.here} machine={data.machine} session={sessionId}>
                <Under place={place} sessionId={sessionId} name={name} />
              </PlaceRow>
            </li>
          ))}
        </ul>
      ) : (
        <NotYet read={read} failed={t("places.unread")} />
      )}
      <div className="flex flex-wrap gap-2">
        {shown.length < every.length && (
          <Button type="button" data-pane-action size="sm" onClick={() => setAll(true)}>
            {t("inside.tools.more", { count: every.length })}
          </Button>
        )}
        <Button
          type="button"
          data-pane-action
          size="sm"
          variant="ghost"
          onClick={() => {
            onLeave();
            void navigate(settings);
          }}
        >
          <Settings2 aria-hidden />
          {t("add.con.manage")}
        </Button>
      </div>
    </section>
  );
}
