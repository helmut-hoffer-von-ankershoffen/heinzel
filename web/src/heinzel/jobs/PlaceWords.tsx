// One place on a card (ADR 0197): what the Heinzel does there as a sentence, and below it, for who wants to know, which
// tools these are. Their names are the place's own words, so they stand apart from hz's sentence. So is what it calls
// looking up: hz says that, and promises nothing in its name.
import { useMutation } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { type MayTools, placeWords, whyAgain, wordOf } from "./places";
import { seen } from "./words";

/** What hz writes instead of a value that may be a key. */
const DOTS = "••••";

function Named({ label, names }: { label: string; names: readonly string[] }) {
  if (names.length === 0) return null;
  return (
    <p>
      {label} {names.map(seen).join(", ")}
    </p>
  );
}

/** Where the tools come from, by the name it has there: two places may read alike in the sentence. */
function sourceOf({ place, behind }: MayTools): string | null {
  const name = seen(place.slice(place.indexOf(":") + 1));
  if (place.startsWith("plugin:")) return t("jobs.places.fromPlugin", { name });
  if (!place.startsWith("mcp:")) return null;
  return behind ? t("jobs.places.behind", { name, program: seen(behind) }) : t("jobs.places.fromClaude", { name });
}

/** How the program is set up, in full, once the person presses; it is asked for then, and kept nowhere. */
function Hidden({ name }: { name: string }) {
  const { data, error, isError, isPending, mutate } = useMutation({
    mutationFn: () => unwrap(api.GET("/system/claude/program", { params: { query: { name } } })),
    gcTime: 0,
  });
  if (data !== undefined) return <p className="break-all font-mono">{seen(data)}</p>;
  return (
    <div className="flex flex-wrap items-center gap-2 py-1">
      {t("jobs.places.hidden")}
      <Button
        variant="outline"
        size="sm"
        aria-label={t("jobs.places.showLabel", { name: seen(name) })}
        disabled={isPending}
        onClick={() => mutate()}
      >
        {t("jobs.places.show")}
      </Button>
      {isError && <p role="alert">{reasonOf(error)}</p>}
    </div>
  );
}

/** `before` is what the Heinzel had there until now, when a new yes is asked for. */
export function PlaceWords({ may, before }: { may: MayTools; before?: MayTools }) {
  const source = sourceOf(may);
  const small = [whyAgain(may, before), wordOf(may)].filter((line) => line !== null);
  return (
    <>
      {placeWords(may)}
      {small.map((line) => (
        <span key={line} className="block text-xs text-muted-foreground">
          {line}
        </span>
      ))}
      <details className="text-xs text-muted-foreground">
        <summary className="cursor-pointer py-1">{t("jobs.places.which")}</summary>
        <Named label={t("jobs.places.whichLooks")} names={may.looks} />
        <Named label={t("jobs.places.whichPrepares")} names={may.prepares} />
        {source && <p className="break-words">{source}</p>}
        {may.behind.includes(DOTS) && <Hidden name={may.place.slice(may.place.indexOf(":") + 1)} />}
      </details>
    </>
  );
}
