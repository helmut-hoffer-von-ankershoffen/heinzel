// A picture from the web in an answer, as hz keeps it with the chat (ADR 0257). It comes from hz alone: the browser never
// asks the site it is from. Its place is as large as the picture will be before it is there, so nothing below it moves.
import { useQuery } from "@tanstack/react-query";
import { type CSSProperties, lazy, Suspense, useContext, useEffect, useRef, useState } from "react";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { PictureSource } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { AnswerPlace } from "./place";
import { type Reference, siteOf, sourceOf } from "./reference";

const LargePicture = lazy(() => import("./LargePicture"));

/** How high it stands: large alone, smaller in a list, small in a table. */
const HIGH = "[--high:16rem] [li_&]:[--high:10rem] [td_&]:[--high:5.5rem]";
/** Several of one paragraph are tiles of one shape, two or more side by side; the whole picture is a tap away. */
const TILE =
  "[p:has([data-picture]~[data-picture])>&]:w-[calc(50%-0.75rem)] [p:has([data-picture]~[data-picture])>&]:max-w-56 [p:has([data-picture]~[data-picture])>&]:[--shape:4/3]";

/** After so long it is asked for again when hz gave no answer, as while it starts anew. */
const AGAIN_MS = 10_000;
/** Whether asking again may help: hz did not say that there is no such picture. */
const mayCome = (error: unknown) => error !== null && !(error instanceof ApiError && error.status < 500);

/** Whether it has come near what is seen; from then on it is loaded. */
function useNear() {
  const place = useRef<HTMLSpanElement>(null);
  const [near, setNear] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (near || !place.current) return;
    const seen = new IntersectionObserver((entries) => entries.some((entry) => entry.isIntersecting) && setNear(true), {
      rootMargin: "600px",
    });
    seen.observe(place.current);
    return () => seen.disconnect();
  }, [near]);
  return { place, near };
}

export function Picture({
  reference,
  alt,
  source,
  writing,
}: {
  reference: Reference;
  alt: string;
  /** Where it is from, as the answer says; one that is still being written doesn't yet. */
  source?: string;
  writing: boolean;
}) {
  const sessionId = useContext(AnswerPlace)?.sessionId ?? "";
  const { place, near } = useNear();
  const opener = useRef<HTMLButtonElement>(null);
  const [large, setLarge] = useState(false);
  const { file, width, height } = reference;
  const kept = useQuery({
    queryKey: keys.heinzel.webPicture(sessionId, file),
    queryFn: () => unwrap(api.GET("/heinzel/web-picture", { params: { query: { session_id: sessionId, file } } })),
    enabled: near && sessionId !== "",
    staleTime: Number.POSITIVE_INFINITY,
    retry: 1,
    refetchInterval: ({ state }) => (mayCome(state.error) ? AGAIN_MS : false),
    refetchOnWindowFocus: ({ state }) => mayCome(state.error),
  });
  const from = sourceOf(kept.data?.source ?? source);
  const words = alt || kept.data?.words || t("answer.picture");
  // It stays that way while hz is asked again, so that the text does not jump each time.
  if (!kept.data && (kept.isError || kept.errorUpdateCount > 0))
    return (
      <span data-picture="gone" className="text-muted-foreground">
        {t("answer.picture.gone", { words })} {from && !writing && <From source={from} />}
      </span>
    );
  const shown = kept.data ? `data:image/jpeg;base64,${kept.data.picture}` : "";
  const by = [kept.data?.by, kept.data?.licence].filter(Boolean).join(", ");
  const ratio = width / height;
  return (
    <span
      ref={place}
      data-picture=""
      className={cn(
        "my-1 mr-2 inline-flex w-(--wide) max-w-full flex-col align-top last:mr-0 [td_&]:max-w-none [--shape:var(--own)]",
        HIGH,
        TILE,
      )}
      style={{ "--wide": `calc(var(--high) * ${ratio.toFixed(4)})`, "--own": `${width}/${height}` } as CSSProperties}
    >
      <Button
        ref={opener}
        type="button"
        variant="ghost"
        aria-label={t("answer.picture.look", { words })}
        disabled={writing || !shown}
        className="block aspect-(--shape) h-auto w-full overflow-hidden rounded-lg bg-muted p-0 disabled:opacity-100"
        onClick={() => setLarge(true)}
      >
        {shown && <img src={shown} alt={words} className="block size-full object-cover" />}
      </Button>
      {/* One line, kept free until it is known, so that nothing below moves. */}
      <span className="block h-5 truncate text-xs leading-5 text-muted-foreground">
        {from && (writing ? siteOf(from) : <From source={from} />)}
        {by && `, ${by}`}
      </span>
      {large && kept.data && (
        <Suspense fallback={null}>
          <LargePicture picture={kept.data} words={words} opener={opener} onClose={() => setLarge(false)} />
        </Suspense>
      )}
    </span>
  );
}

export function From({ source }: { source: URL }) {
  return (
    <PictureSource href={source.href} label={t("answer.picture.from", { site: siteOf(source) })}>
      {siteOf(source)}
    </PictureSource>
  );
}
