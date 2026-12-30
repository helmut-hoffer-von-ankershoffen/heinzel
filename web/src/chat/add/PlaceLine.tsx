// Where the person is, behind the plus: one line that shares it from this device, and once it is shared says so and
// opens the page with the rest (PlacePage). It does what Settings > Places does, with the same functions (ADR 0251).
import { ChevronRight, ExternalLink, MapPin } from "lucide-react";
import { type RefObject, useState } from "react";
import { createPortal } from "react-dom";
import type { SchemaPlacesView } from "@/api/client";
import { usePlaces } from "@/api/queries";
import { t } from "@/i18n";
import { useSharing } from "@/place/share";
import { MenuLine } from "./MenuLine";

type Props = {
  line: RefObject<HTMLButtonElement | null>;
  /** Its page is open. */
  open: boolean;
  onOpen: () => void;
};

/** No line at all where this hz knows no places, or while it has not said so. */
export function PlaceLine(props: Props) {
  const { data, isFetching } = usePlaces();
  return data ? <Line {...props} view={data} looking={isFetching} /> : null;
}

function Line({ line, open, onOpen, view, looking }: Props & { view: SchemaPlacesView; looking: boolean }) {
  const sharing = useSharing(view);
  const [pressed, setPressed] = useState(false);
  const { place, known, note } = view.you;
  const { asking, change, no, said, tooOld, allow } = sharing;
  const waits = asking || (said === "given" && !known && looking);
  const outcome = (): string => {
    if (!pressed) return "";
    if (tooOld) return t("places.updateApp");
    if (waits) return t("add.place.asking");
    return no ?? change.error?.message ?? (said === "given" ? note : t("add.place.failed"));
  };
  const words = outcome();
  const town = place?.town;
  const shared = town ? t(place.near ? "add.place.sharedNear" : "add.place.sharedAt", { town }) : t("add.place.shared");
  return (
    <>
      {/* A menu holds only its lines, so what is said aloud stands beside it. */}
      {createPortal(
        <p role="status" className="sr-only">
          {words}
        </p>,
        document.body,
      )}
      {/* One button in both states: the focus stays on it when the press has worked. */}
      <MenuLine
        ref={line}
        sign={MapPin}
        aria-busy={waits}
        aria-haspopup={known ? "dialog" : undefined}
        aria-expanded={known ? open : undefined}
        aside={
          known && (
            <>
              <span className="max-w-36 truncate text-muted-foreground text-xs">{shared}</span>
              <ChevronRight aria-hidden="true" />
            </>
          )
        }
        onClick={() => {
          if (known) return onOpen();
          setPressed(true);
          if (!sharing.busy && !tooOld) void sharing.use();
        }}
      >
        {t(known ? "add.place.on" : "add.place.share")}
      </MenuLine>
      {!known && words && (
        <p data-place-said="" className="px-3 pb-2 text-muted-foreground text-xs">
          {words}
        </p>
      )}
      {!known && allow && !waits && (
        <MenuLine sign={ExternalLink} onClick={allow}>
          {t("places.allow")}
        </MenuLine>
      )}
    </>
  );
}
