// What went with a message, in the person's bubble: photos as photos, everything else as a small card. Their small
// pictures come from this window's memory, or, after a reload and on another device, from hz as they come into view.
import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { keys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { ThingSign } from "./AddedRow";
import { about } from "./size";
import { pictureOf } from "./things";
import type { Thing } from "./types";

const BigView = lazy(() => import("./BigView"));

function SentThing({
  sessionId,
  thing,
  alone,
  onLook,
}: {
  sessionId: string;
  thing: Thing;
  alone: boolean;
  onLook: (thing: Thing) => void;
}) {
  const place = useRef<HTMLButtonElement>(null);
  const kept = pictureOf(thing.id);
  const pictured = thing.kind === "picture" || thing.kind === "pdf";
  const [near, setNear] = useState(false);
  useEffect(() => {
    if (kept || !pictured || !place.current || typeof IntersectionObserver === "undefined") return;
    const seen = new IntersectionObserver((entries) => entries.some((entry) => entry.isIntersecting) && setNear(true), {
      rootMargin: "200px",
    });
    seen.observe(place.current);
    return () => seen.disconnect();
  }, [kept, pictured]);
  const small = useQuery({
    queryKey: keys.heinzel.thingView(sessionId, thing.id, 1, "small"),
    queryFn: () => import("./server").then(({ viewThing }) => viewThing(sessionId, thing.id, 1, false)),
    enabled: near && !kept && thing.here,
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  const shown = kept || (small.data?.picture ? `data:image/jpeg;base64,${small.data.picture}` : "");
  // hz no longer has it: the message keeps its name, and there is nothing to open.
  if (thing.kind === "folder" || !thing.here)
    return (
      <div className="flex w-56 max-w-full items-center gap-2 rounded-lg bg-background p-2 text-foreground">
        <ThingSign kind={thing.kind} />
        <Words thing={thing} />
      </div>
    );
  if (thing.kind === "picture") {
    // Its place is as large as the photo will be, before it is there: nothing below it moves.
    const ratio = thing.width && thing.height ? thing.width / thing.height : 1;
    return (
      <Button
        type="button"
        ref={place}
        variant="ghost"
        aria-label={t("add.look", { name: thing.name })}
        title={thing.name}
        className={cn("overflow-hidden rounded-lg bg-background p-0", alone ? "h-auto max-w-full" : "size-24")}
        style={
          // In pixels: WebKit counts a width in percent as nothing where the bubble is as wide as what is in it.
          alone ? { aspectRatio: String(ratio), width: Math.round(Math.min(260, 260 * ratio)) } : undefined
        }
        onClick={() => onLook(thing)}
      >
        {shown ? <img src={shown} alt="" className="size-full object-cover" /> : <ThingSign kind="picture" />}
      </Button>
    );
  }
  return (
    <Button
      type="button"
      ref={place}
      variant="ghost"
      title={thing.name}
      className="h-auto w-56 max-w-full justify-start gap-2 rounded-lg bg-background p-1.5 text-foreground"
      onClick={() => onLook(thing)}
    >
      <span className="sr-only">{t("add.lookAt")} </span>
      <span className="grid size-11 shrink-0 place-items-center overflow-hidden rounded-md bg-muted">
        {shown ? <img src={shown} alt="" className="size-full object-cover" /> : <ThingSign kind={thing.kind} />}
      </span>
      <Words thing={thing} />
    </Button>
  );
}

const Words = ({ thing }: { thing: Thing }) => (
  <span className="min-w-0 flex-1 text-left text-xs">
    <span className="block truncate font-medium">{thing.name}</span>
    <span className="block truncate font-normal text-muted-foreground">
      {thing.here ? about(thing) : t("add.taken")}
    </span>
  </span>
);

export function SentThings({ sessionId, things }: { sessionId: string; things?: Thing[] | null }) {
  const [looked, setLooked] = useState<Thing | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  if (!things?.length) return null;
  const alone = things.length === 1;
  return (
    <>
      <ul aria-label={t("add.sent")} className="flex max-w-full flex-wrap justify-start gap-1.5 not-last:mb-1.5">
        {things.map((thing) => (
          <li key={thing.id} className="max-w-full">
            <SentThing
              sessionId={sessionId}
              thing={thing}
              alone={alone}
              onLook={(at) => {
                opener.current = document.activeElement as HTMLElement | null;
                setLooked(at);
              }}
            />
          </li>
        ))}
      </ul>
      {looked && (
        <Suspense fallback={null}>
          <BigView sessionId={sessionId} thing={looked} opener={opener} onClose={() => setLooked(null)} />
        </Suspense>
      )}
    </>
  );
}
