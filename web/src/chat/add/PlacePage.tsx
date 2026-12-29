// The page behind the line of the place: what hz knows now, "I'm at home", "I'm at work" or any other name for here
// (ADR 0264) with Undo, and the press that ends the sharing from this device.
import { Briefcase, House, type LucideIcon, MapPinOff, MapPinPlus, RotateCcw } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { SchemaPlacesView } from "@/api/client";
import { usePlaces } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { inAnApp } from "@/place/device";
import { Names } from "@/place/Names";
import { distanceWords, useChangeNamedPlaces, useNamedPlaces, useNameHere } from "@/place/named";
import { useSharing } from "@/place/share";

function Row({ sign: Sign, children, ...props }: { sign: LucideIcon } & React.ComponentProps<"button">) {
  return (
    <Button
      type="button"
      variant="ghost"
      className="h-11 w-full justify-start gap-3 px-3 text-sm font-normal [&_svg]:size-5 [&_svg]:text-icon"
      {...props}
    >
      <Sign aria-hidden="true" />
      {children}
    </Button>
  );
}

export function PlacePage({ back, onStopped }: { back: ReactNode; onStopped: () => void }) {
  const { data } = usePlaces();
  return (
    <>
      {back}
      {data && <Page view={data} onStopped={onStopped} />}
    </>
  );
}

function Page({ view, onStopped }: { view: SchemaPlacesView; onStopped: () => void }) {
  const { know, busy, stop, change } = useSharing(view);
  const { data: named } = useNamedPlaces();
  return (
    <>
      <p className="px-3 py-1.5 text-muted-foreground text-xs">{view.you.note}</p>
      {named?.on && <NameHere />}
      {know && (
        <>
          <hr className="my-1.5 border-border" />
          <Row sign={MapPinOff} onClick={() => !busy && stop(onStopped)}>
            {t("add.place.stop")}
          </Row>
        </>
      )}
      {change.error && (
        <p role="alert" className="px-3 pb-1.5 text-bad text-xs">
          {change.error.message}
        </p>
      )}
      <div className="px-3 pt-1 pb-1.5">
        <Names view={view} />
      </div>
    </>
  );
}

function NameHere() {
  const name = useNameHere();
  const undo = useChangeNamedPlaces();
  const [other, setOther] = useState<string | null>(null);
  const field = useId();
  /** Where the focus goes when what had it is gone. */
  const rest = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const asked = other !== null;
  useEffect(() => {
    if (asked) input.current?.focus(); // the press on the line above asked for this field
  }, [asked]);
  const busy = name.isPending || undo.isPending;
  const say = (words: string) => {
    if (busy || !words.trim()) return;
    undo.reset();
    name.mutate(words.trim(), { onSuccess: closed });
  };
  const closed = () => {
    if (asked) rest.current?.focus();
    setOther(null);
  };
  const set = name.data?.place;
  const before = name.data?.before;
  const takeBack = () => {
    if (!set || busy) return;
    undo.mutate(before ? { what: "restore", place: before } : { what: "forget", place: set.id, sure: false }, {
      onSuccess: () => rest.current?.focus(),
    });
  };
  const said = (): string => {
    if (name.isPending) return t("add.place.naming");
    if (undo.isSuccess) return t("add.place.undone");
    if (!set) return "";
    const facts = { name: set.name, km: distanceWords(set.km) };
    return [
      set.where ? t("add.place.setIn", { ...facts, where: set.where }) : t("add.place.set", facts),
      before?.where && before.where !== set.where ? t("add.place.moved", { where: before.where }) : "",
      inAnApp() ? "" : t("add.place.rounded"),
    ]
      .filter(Boolean)
      .join(" ");
  };
  const error = name.error ?? undo.error;
  return (
    <>
      <Row sign={House} onClick={() => say("Home")}>
        {t("add.place.home")}
      </Row>
      <Row sign={Briefcase} onClick={() => say("Work")}>
        {t("add.place.work")}
      </Row>
      <Row
        ref={rest}
        sign={MapPinPlus}
        aria-expanded={asked}
        onClick={() => {
          if (undo.isSuccess) {
            undo.reset(); // “Undone” has been read
            name.reset();
          }
          setOther(asked ? null : "");
        }}
      >
        {t("add.place.other")}
      </Row>
      {other !== null && (
        <div className="space-y-1.5 px-3 pb-2">
          <label htmlFor={field} className="block text-sm">
            {t("add.place.name")}
          </label>
          <div className="flex gap-2">
            <input
              id={field}
              ref={input}
              value={other}
              maxLength={40}
              autoComplete="off"
              onKeyDown={(event) => {
                if (event.key !== "Enter" || event.nativeEvent.isComposing) return;
                event.preventDefault(); // the chat's own form is around it, and would send the message
                say(other);
              }}
              onChange={(event) => setOther(event.target.value)}
              className="h-11 min-w-0 flex-1 rounded-lg border border-border bg-card px-3 text-ui"
            />
            <Button type="button" className="h-11" disabled={!other.trim()} onClick={() => say(other)}>
              {t("add.place.keep")}
            </Button>
          </div>
        </div>
      )}
      <p role="status" className="px-3 text-sm empty:hidden">
        {error ? "" : said()}
      </p>
      {error && !busy && (
        <p role="alert" className="px-3 text-bad text-sm">
          {error.message}
        </p>
      )}
      {set && !name.isPending && !undo.isSuccess && (
        <Row sign={RotateCcw} onClick={takeBack}>
          {t("named.undo")}
        </Row>
      )}
    </>
  );
}
