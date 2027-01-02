// The widgets Heinzels made, as cards of Today (ADR 0238). Everything the person can say about one is in its menu too.
import {
  ArrowLeft,
  ArrowRight,
  Ellipsis,
  EyeOff,
  type LucideIcon,
  Maximize2,
  Minimize2,
  PanelTop,
  PanelTopClose,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { SIZES } from "@/components/Contributions";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { useNow } from "@/heinzel/news";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
import { useOpenChat } from "@/lib/chatIntent";
import { cn } from "@/lib/utils";
import { MadeFigure } from "./MadeFigure";
import { MadeGoesOn } from "./MadeGoesOn";
import { type Change, type Made, type Size, useChangeMade, useMade } from "./queries";

const STEPS: Size[] = ["small", "medium", "wide"];

/** The place just before or after a neighbour; `beyond` is the one behind that neighbour. */
const between = (next?: Made, beyond?: Made, step = 1): number | undefined => {
  if (!next) return undefined;
  const at = next.artifact.order;
  return beyond && beyond.artifact.order !== at ? (at + beyond.artifact.order) / 2 : at + step;
};

function MadeMenu({ made, all }: { made: Made; all: Made[] }) {
  const anchor = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const change = useChangeMade(made);
  const { artifact } = made;
  const at = all.indexOf(made);
  const [bigger, smaller] = [1, -1].map((step) => STEPS[STEPS.indexOf(artifact.size) + step]);
  const inBar = artifact.places.includes("top");
  const earlier = between(all[at - 1], all[at - 2], -1);
  const later = between(all[at + 1], all[at + 2], 1);
  const items: [icon: LucideIcon, words: string, change: Change | null | undefined][] = [
    [Maximize2, t("made.bigger"), bigger && { size: bigger }],
    [Minimize2, t("made.smaller"), smaller && { size: smaller }],
    [ArrowLeft, t("made.earlier"), earlier === undefined ? undefined : { order: earlier }],
    [ArrowRight, t("made.later"), later === undefined ? undefined : { order: later }],
    inBar ? [PanelTopClose, t("made.notInBar"), { place: "today" }] : [PanelTop, t("made.inBar"), { place: "both" }],
    ...(inBar ? [[EyeOff, t("made.onlyBar"), { place: "top" }] as [LucideIcon, string, Change]] : []),
    [Trash2, t("made.remove"), null],
  ];
  return (
    <div ref={anchor}>
      <PaneAction ghost icon={Ellipsis} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        {t("made.menu", { title: artifact.title })}
      </PaneAction>
      {open && (
        <AnchoredPopover
          anchor={anchor}
          onClose={() => setOpen(false)}
          outsideCloses
          into="first"
          role="menu"
          aria-label={t("made.menu", { title: artifact.title })}
          className="w-56 rounded-xl border border-border bg-popover p-1 text-sm shadow-lg"
        >
          {items.map(
            ([Icon, words, wanted]) =>
              wanted !== undefined && (
                <Button
                  key={words}
                  variant="ghost"
                  type="button"
                  role="menuitem"
                  onClick={() => {
                    setOpen(false);
                    change.mutate(wanted);
                  }}
                  className={cn(
                    "flex h-auto min-h-9 w-full justify-start gap-2.5 px-2.5 text-left font-normal pointer-coarse:min-h-11",
                    wanted === null && "text-bad",
                  )}
                >
                  <Icon aria-hidden />
                  {words}
                </Button>
              ),
          )}
        </AnchoredPopover>
      )}
    </div>
  );
}

/** The Heinzel that made it; a press opens its chat. */
export function MadeBy({ made: { session_id, after_reading, ...then } }: { made: Made }) {
  const openChat = useOpenChat();
  const { name = then.name, look } = useNow(session_id, { name: then.name, look: then.look ?? undefined });
  return (
    <Button
      variant="ghost"
      type="button"
      onClick={() => openChat(session_id)}
      title={t("contrib.text.chat", { name })}
      className="-mx-1 flex h-auto w-fit max-w-full justify-start gap-1.5 rounded px-1 text-left text-xs font-normal text-muted-foreground hover:bg-accent/60"
    >
      <HeinzelAvatar view="bust" {...appearanceLook(look)} className="size-5 shrink-0 overflow-hidden rounded-full" />
      <span className="min-w-0 truncate">{t(after_reading ? "made.byAfterReading" : "made.by", { name })}</span>
    </Button>
  );
}

function MadeCard({ made, all, focused }: { made: Made; all: Made[]; focused: boolean }) {
  const { artifact } = made;
  const item = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (!focused) return;
    item.current?.scrollIntoView?.({ block: "center" });
    item.current?.focus({ preventScroll: true });
  }, [focused]);
  return (
    <li
      ref={item}
      tabIndex={focused ? -1 : undefined}
      aria-current={focused || undefined}
      data-made={artifact.artifact_id}
      data-size={artifact.size}
      className={cn(
        "relative flex min-w-0 flex-col gap-1 rounded-lg border-l-4 border-l-border bg-card p-3 text-sm shadow-sm",
        SIZES[artifact.size],
        focused && "ring-2 ring-ring",
      )}
    >
      <PaneChrome>
        <MadeMenu made={made} all={all} />
      </PaneChrome>
      <MadeFigure made={made} />
      <MadeGoesOn made={made} />
      <div className="mt-auto pt-1">
        <MadeBy made={made} />
      </div>
    </li>
  );
}

export function MadeCards() {
  const [params] = useSearchParams();
  const maker = params.get("maker");
  const widget = params.get("widget");
  const query = useMade();
  const all = (query.data ?? []).filter(({ artifact }) => artifact.places.includes("today"));
  const selected =
    maker && widget && !query.isError
      ? all.find((row) => row.session_id === maker && row.artifact.artifact_id === widget)
      : undefined;
  const missing = maker && widget && !query.isPending && !selected;
  return (
    <>
      {missing && (
        <li className="text-sm text-muted-foreground" role="status">
          {t("workflow.widget.missing")}
        </li>
      )}
      {all.map((made) => (
        <MadeCard
          key={JSON.stringify([made.session_id, made.artifact.artifact_id])}
          made={made}
          all={all}
          focused={selected === made}
        />
      ))}
    </>
  );
}
