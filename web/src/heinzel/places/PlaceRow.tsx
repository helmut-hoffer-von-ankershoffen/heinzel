// One connector: what it is, whether it works, and at its end the one thing to do about it. The same row stands behind
// the plus of a chat, in its side panel and in Settings; `children` is what only one of them has to say.
import { Ellipsis, ExternalLink, LoaderCircle, type LucideIcon, RefreshCw, Trash2, Unplug } from "lucide-react";
import { type ReactNode, useId, useRef, useState } from "react";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { cn } from "@/lib/utils";
import { checking, isOff, type PlaceChange, type ToolPlace, usable, useChangePlaces, useSignIn } from "./places";

const ACTION = "h-8 shrink-0 rounded-full px-3 text-sm pointer-coarse:h-11 pointer-coarse:px-4";

/** What one can't switch on here says at once what to do instead. */
const SAYS_WHY: ReadonlySet<ToolPlace["state"]> = new Set(["sign-in", "in-claude", "not-possible"]);

type Change = ReturnType<typeof useChangePlaces>;

/** On or off, for this chat alone or, without one, for every Heinzel here. It turns with the press. */
function PlaceSwitch({
  place,
  named,
  session,
  change,
}: {
  place: ToolPlace;
  /** Where its name stands. */
  named: string;
  session: string | undefined;
  change: Change;
}) {
  const label = useId();
  const asked = change.isPending && change.variables.does === "switch-place" ? change.variables.on : null;
  const on = asked ?? usable(place);
  return (
    <span className="flex items-center gap-2 pr-1 text-muted-foreground text-xs">
      {session && (
        <span id={label} className="sr-only">
          {t("places.inChat")}
        </span>
      )}
      <span aria-hidden title={place.account ? t("places.connectedAs", { account: place.account }) : undefined}>
        {t(on ? "places.on" : "places.off")}
      </span>
      <Switch
        labelledBy={session ? `${named} ${label}` : named}
        on={on}
        disabled={change.isPending}
        onToggle={() =>
          change.mutate({
            does: "switch-place",
            place: place.place,
            on: !on,
            // One that is off everywhere is on everywhere: nobody would look for it in Settings then.
            session_id: place.state === "off" ? undefined : session,
          })
        }
      />
    </span>
  );
}

/** What is done rarely, behind three dots. */
function More({ place, change }: { place: ToolPlace; change: Change }) {
  const [open, setOpen] = useState(false);
  const dots = useRef<HTMLButtonElement>(null);
  const { place: id, state } = place;
  const lines: { sign: LucideIcon; words: string; change: PlaceChange }[] = [];
  if (usable(place))
    lines.push({ sign: RefreshCw, words: t("places.refresh"), change: { does: "refresh-place", place: id } });
  // What the Claude account has is disconnected there; here it is switched off.
  if ((state === "signed-in" || state === "expired") && place.source !== "account")
    lines.push({ sign: Unplug, words: t("places.disconnect"), change: { does: "disconnect", place: id } });
  lines.push({ sign: Trash2, words: t("places.remove"), change: { does: "remove-place", place: id } });
  return (
    <>
      <Button
        type="button"
        ref={dots}
        variant="ghost"
        size="icon"
        aria-label={t("places.more", { name: place.name })}
        title={t("places.more", { name: place.name })}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-busy={change.isPending || undefined}
        className="shrink-0 pointer-coarse:size-11"
        onClick={() => setOpen((shown) => !shown)}
      >
        {change.isPending ? <LoaderCircle aria-hidden className="animate-spin" /> : <Ellipsis aria-hidden />}
      </Button>
      {open && (
        <AnchoredPopover
          anchor={dots}
          into="first"
          role="menu"
          aria-label={t("places.more", { name: place.name })}
          className="w-52"
          onClose={() => setOpen(false)}
        >
          {lines.map(({ sign: Sign, words, change: wanted }) => (
            <Button
              type="button"
              key={wanted.does}
              role="menuitem"
              variant="ghost"
              className={cn(
                "h-9 w-full justify-start gap-3 px-3 text-sm font-normal pointer-coarse:h-11",
                wanted.does === "remove-place" && "text-bad",
              )}
              onClick={() => {
                setOpen(false);
                change.mutate(wanted);
              }}
            >
              <Sign aria-hidden />
              {words}
            </Button>
          ))}
        </AnchoredPopover>
      )}
    </>
  );
}

export function PlaceRow({
  place,
  here = isLocalServer(),
  machine = "",
  onPick,
  onConnect,
  picked = false,
  session,
  count = false,
  children,
}: {
  place: ToolPlace;
  /** `here` of the list: whether this page runs on the Mac hz runs on. */
  here?: boolean;
  /** `machine` of the list: that Mac's name. */
  machine?: string;
  /** A press on a place that works picks it, as behind the plus of a chat. */
  onPick?: () => void;
  /** "Connect" was pressed; whoever listens also says when it is there. */
  onConnect?: () => void;
  picked?: boolean;
  /** The chat the list is about: switching goes for it alone. Without one, for every Heinzel here. */
  session?: string;
  /** Say how many tools it has, behind what it does. */
  count?: boolean;
  /** Stands under the row, as wide as it is. */
  children?: ReactNode;
}) {
  const {
    running: busy,
    waiting,
    url,
    code,
    asks: first,
    unopened,
    problem,
    done,
    start,
    open,
    cancel,
  } = useSignIn(place);
  const change = useChangePlaces();
  const [went, setWent] = useState(false);
  const nameId = useId();
  const { name, state } = place;
  const works = usable(place);
  const asks = checking(place);
  const tools =
    count && place.tools ? t(place.tools === 1 ? "places.tool" : "places.tools", { count: place.tools }) : "";
  const about = tools ? [place.about.replace(/\.$/, ""), tools].filter(Boolean).join(" · ") : place.about;
  // Its program ended because macOS lets it read nothing: the way out stands beside what went wrong.
  const files = !busy && place.needs_files ? (place.last_fault?.text ?? "") : "";
  const connects = !works && (busy || state === "sign-in" || state === "expired");
  // On the Mac hz runs on the page has opened by itself; elsewhere the words name that Mac, or the page opens here.
  const answers = !waiting
    ? "places.starting"
    : unopened
      ? "places.unopened"
      : url || here
        ? "places.waiting"
        : "places.waitingThere";
  const said = change.data && "said" in change.data ? change.data.said : "";
  const failed = change.error ? change.error.message || t("places.failed") : "";
  const line = busy
    ? ""
    : problem ||
      (state === "expired"
        ? t("places.expired", { name })
        : failed || said || (SAYS_WHY.has(state) ? place.why : "")) ||
      files ||
      (state === "unknown" ? (place.last_fault?.text ?? "") : "");

  const face = (
    <>
      <span
        aria-hidden
        className={cn(
          "grid size-9 shrink-0 place-items-center rounded-lg border border-border bg-background font-semibold text-sm",
          isOff(place) && "opacity-50",
        )}
      >
        {place.letter}
      </span>
      <span className="min-w-0 flex-1 text-left">
        <span id={nameId} className="block truncate font-medium text-sm">
          {name}
        </span>
        {done && !onConnect ? (
          <span role="status" className="block font-medium text-xs">
            {t("places.done", { name })}
          </span>
        ) : (
          about && <span className="line-clamp-3 font-normal text-muted-foreground text-xs leading-4">{about}</span>
        )}
      </span>
    </>
  );

  return (
    <div data-place={busy ? "waiting" : state} className="min-w-0">
      <div className="flex min-h-13 min-w-0 items-center gap-1">
        {works && onPick ? (
          <Button
            type="button"
            variant="ghost"
            aria-pressed={picked}
            data-place-pick=""
            className="h-auto min-h-13 min-w-0 flex-1 justify-start gap-3 whitespace-normal px-2 py-1.5"
            onClick={onPick}
          >
            {face}
          </Button>
        ) : (
          <div className="flex min-w-0 flex-1 items-center gap-3 px-2 py-1.5">{face}</div>
        )}
        <div data-row-actions="" className="flex shrink-0 items-center gap-1">
          {asks ? (
            <span role="status" className="px-3 text-muted-foreground text-xs">
              {t("places.checking")}
            </span>
          ) : works || isOff(place) ? (
            <PlaceSwitch place={place} named={nameId} session={session} change={change} />
          ) : connects ? (
            // One button from Connect to Cancel, so that the keyboard stays on it.
            <Button
              type="button"
              variant={busy ? "ghost" : "outline"}
              className={ACTION}
              aria-label={busy ? undefined : t("places.connectName", { name })}
              onClick={() => {
                if (busy) return cancel();
                onConnect?.();
                start();
              }}
            >
              {t(busy ? "places.cancel" : "places.connect")}
            </Button>
          ) : state === "in-claude" && (went || !place.link) ? (
            // Claude has its page open, or could not reach it: hz looks there again when the person says so.
            <Button
              type="button"
              variant="outline"
              className={ACTION}
              disabled={change.isPending}
              onClick={() => change.mutate({ does: "refresh-place", place: place.place })}
            >
              {t(place.link ? "places.lookAgain" : "places.again")}
            </Button>
          ) : place.link ? (
            // In the person's own browser, where they are signed in to Claude; hz's built-in one may not be.
            <Button
              type="button"
              variant="outline"
              className={ACTION}
              aria-label={t("places.inClaudeName", { name })}
              onClick={() => {
                window.open(place.link, "_blank", "noopener,noreferrer");
                setWent(true);
              }}
            >
              {t("places.inClaude")}
            </Button>
          ) : null}
          <More place={place} change={change} />
        </div>
      </div>
      <div className="pr-2 pl-14 text-muted-foreground text-xs empty:hidden">
        {busy && (
          <div role="status" className="flex flex-wrap items-center gap-2 pb-2">
            {waiting && first ? (
              <span>{first}</span>
            ) : (
              <span className="flex items-center gap-1.5">
                <LoaderCircle aria-hidden className="size-3.5 animate-spin motion-reduce:animate-none" />
                {t(answers, { machine: machine || t("places.itsMac") })}
              </span>
            )}
            {code && (
              <span>
                {t("places.code", { name })} <code className="text-foreground">{code}</code>
              </span>
            )}
            {waiting && url.startsWith("https://") ? (
              <PaneAction icon={ExternalLink} href={url}>
                {t("places.open", { name })}
              </PaneAction>
            ) : waiting ? (
              <Button type="button" variant="outline" className={ACTION} onClick={open}>
                {t(first ? "places.openPage" : "places.openAgain")}
              </Button>
            ) : null}
          </div>
        )}
        {line && (
          <p role={problem || failed ? "alert" : said ? "status" : undefined} className="pb-2">
            {line}
          </p>
        )}
        {files &&
          (here ? (
            <Button
              type="button"
              variant="outline"
              className={cn(ACTION, "mb-2")}
              disabled={change.isPending}
              onClick={() => change.mutate({ does: "open-file-access" })}
            >
              {t("places.files")}
            </Button>
          ) : (
            <p className="pb-2">{t("places.filesThere", { machine: machine || t("places.itsMac") })}</p>
          ))}
      </div>
      {children}
    </div>
  );
}
