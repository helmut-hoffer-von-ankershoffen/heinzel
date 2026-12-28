// What goes with the next message, as small tiles above its words: one row that scrolls sideways. A photo shows itself,
// everything else its sign; a ring fills while it goes up, and what is refused says why.
import { CircleAlert, File, FileText, Folder, Image, type LucideIcon, Table, X } from "lucide-react";
import { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState } from "react";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { about, sizeOf } from "./size";
import type { Thing, ThingKind, Tile } from "./types";

const BigView = lazy(() => import("./BigView"));
const SIGN: Record<ThingKind, LucideIcon> = {
  picture: Image,
  pdf: FileText,
  text: FileText,
  table: Table,
  folder: Folder,
  file: File,
};

export function ThingSign({ kind, className }: { kind: ThingKind; className?: string }) {
  const Sign = SIGN[kind];
  return <Sign aria-hidden="true" className={cn("size-6 text-icon", className)} />;
}

const ROUND = 2 * Math.PI * 14;
/** How much of it is up. It turns slowly while hz still looks at what it got. */
function Ring({ part }: { part: number }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={cn("size-8 -rotate-90", part >= 1 && "animate-spin")}>
      <circle cx="16" cy="16" r="14" fill="none" strokeWidth="3" className="stroke-foreground/20" />
      <circle
        cx="16"
        cy="16"
        r="14"
        fill="none"
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray={ROUND}
        strokeDashoffset={ROUND * (1 - Math.min(0.9, Math.max(0.06, part)))}
        className="stroke-foreground transition-[stroke-dashoffset] duration-150"
      />
    </svg>
  );
}

function TileCard({ tile, onLook, onTakeOut }: { tile: Tile; onLook: () => void; onTakeOut: () => void }) {
  const refused = tile.state === "refused";
  const going = tile.state === "going";
  const face = (
    <>
      <span className="relative grid size-14 shrink-0 place-items-center overflow-hidden rounded-lg bg-muted">
        {refused ? (
          <CircleAlert aria-hidden="true" className="size-6 text-bad" />
        ) : tile.shown ? (
          <img src={tile.shown} alt="" className={cn("size-full object-cover", going && "opacity-50")} />
        ) : (
          !going && <ThingSign kind={tile.kind} />
        )}
        {going && (
          <span className="absolute inset-0 grid place-items-center">
            <Ring part={tile.part} />
          </span>
        )}
      </span>
      <span className="min-w-0 flex-1 text-left text-xs">
        {refused ? (
          <span className="line-clamp-4 break-words">{tile.why}</span>
        ) : (
          <>
            <span className="block truncate font-medium">{tile.name}</span>
            <span className="line-clamp-2 text-muted-foreground">
              {tile.thing ? about(tile.thing) : sizeOf(tile.bytes)}
              {tile.thing?.says && `. ${tile.thing.says}`}
            </span>
          </>
        )}
      </span>
    </>
  );
  return (
    <li
      data-thing={tile.state}
      className={cn(
        "relative flex shrink-0 snap-start items-stretch rounded-xl border border-border bg-card",
        refused ? "w-72 border-bad/50" : "w-56",
      )}
    >
      {tile.state === "here" && tile.kind !== "folder" ? (
        <Button
          type="button"
          variant="ghost"
          title={tile.name}
          className="h-auto min-w-0 flex-1 justify-start gap-2 rounded-xl p-1 font-normal"
          onClick={onLook}
        >
          <span className="sr-only">{t("add.lookAt")} </span>
          {face}
        </Button>
      ) : (
        <div className="flex min-w-0 flex-1 items-center gap-2 p-1" title={refused ? undefined : tile.name}>
          {face}
        </div>
      )}
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={t("add.remove", { name: tile.name })}
        title={t("add.remove", { name: tile.name })}
        className="h-auto min-h-11 w-9 shrink-0 self-stretch rounded-l-none rounded-r-xl pointer-coarse:w-11"
        onClick={onTakeOut}
      >
        <X aria-hidden="true" />
      </Button>
    </li>
  );
}

/** What a screen reader hears as things arrive or are refused: the last change, not each percent. */
function heardOf(tiles: Tile[]): string {
  const last = tiles.findLast((tile) => tile.state !== "going");
  if (!last) return "";
  return last.state === "refused" ? (last.why ?? "") : t("add.here", { name: last.name });
}

/** "3 files, 1 folder": a narrow screen shows two of them at most. */
function countOf(tiles: Tile[]): string {
  const goes = tiles.filter((tile) => tile.state !== "refused");
  const folders = goes.filter((tile) => tile.kind === "folder").length;
  const files = goes.length - folders;
  const going = goes.filter((tile) => tile.state === "going").length;
  return [
    files ? t(files === 1 ? "add.files.one" : "add.files.count", { count: files }) : "",
    folders ? t(folders === 1 ? "add.folders.one" : "add.folders.count", { count: folders }) : "",
    going ? t("add.onTheWay", { count: going }) : "",
  ]
    .filter(Boolean)
    .join(", ");
}

export function AddedRow({
  sessionId,
  tiles,
  note,
  onUnderstood,
  onEmptied,
}: {
  sessionId: string;
  tiles: Tile[];
  /** Said once: who gets what is added, and when. */
  note: string;
  onUnderstood: () => void;
  /** The last one is out: writing goes on. */
  onEmptied: () => void;
}) {
  const list = useRef<HTMLUListElement>(null);
  const [looked, setLooked] = useState<Thing | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  // What needs a look stands first; the others follow in the order they were added, and the row stays where one left it.
  const refused = (tile: Tile) => tile.state === "refused";
  const shown = [...tiles.filter(refused), ...tiles.filter((tile) => !refused(tile))];
  const count = tiles.length > 1 ? countOf(tiles) : "";
  const refusals = shown.findIndex((tile) => !refused(tile));
  // The browser holds on to the tile that stood at the left edge and would push a refused one out of sight.
  // biome-ignore lint/correctness/useExhaustiveDependencies: when another one is refused, not at every draw
  useLayoutEffect(() => {
    const row = list.current;
    if (row && row.scrollWidth > row.clientWidth) row.scrollLeft = 0;
  }, [refusals]);
  return (
    <>
      <p role="status" className="sr-only">
        {heardOf(tiles)}
      </p>
      {tiles.length > 0 && (
        // Where they and the words don't both fit, as with a keyboard open in landscape, these scroll.
        <div className="min-h-0 overflow-y-auto">
          {count && <p className="px-3 pt-2 text-muted-foreground text-xs">{count}</p>}
          <ul
            ref={list}
            aria-label={t("add.row")}
            className="flex snap-x scroll-px-2 gap-2 overflow-x-auto overscroll-x-contain px-2 pt-2 pb-1"
          >
            {shown.map((tile, index) => (
              <TileCard
                key={tile.key}
                tile={tile}
                onLook={() => {
                  opener.current = document.activeElement as HTMLElement | null;
                  setLooked(tile.thing ?? null);
                }}
                onTakeOut={() => {
                  void import("./carry").then(({ takeOut }) => takeOut(sessionId, tile));
                  const rest = list.current?.children[index === shown.length - 1 ? index - 1 : index + 1];
                  const after = rest?.querySelector<HTMLElement>("button:last-of-type");
                  if (after) after.focus({ preventScroll: true });
                  else onEmptied();
                }}
              />
            ))}
          </ul>
          {note && (
            <div className="flex items-center gap-2 pr-1 pl-4 text-xs text-muted-foreground">
              <p className="min-w-0 flex-1">{note}</p>
              <PaneAction ghost icon={X} onClick={onUnderstood}>
                {t("add.understood")}
              </PaneAction>
            </div>
          )}
        </div>
      )}
      {looked && (
        <Suspense fallback={null}>
          <BigView sessionId={sessionId} thing={looked} opener={opener} onClose={() => setLooked(null)} />
        </Suspense>
      )}
    </>
  );
}

/** Tells once, on this device and for this company, where what is added goes; a message that was sent says it too. */
export function useToldOnce(company: string | null): { told: boolean; tell: () => void } {
  const key = `hz.chat.told.${company ?? ""}`;
  const [here, setHere] = useState<string | null>(null);
  // Read while drawing: an effect would show the sentence for one frame after every reload.
  const told = useMemo(() => {
    try {
      return here === key || localStorage.getItem(key) !== null;
    } catch {
      return here === key;
    }
  }, [key, here]);
  return {
    told,
    tell: () => {
      if (company === null) return;
      try {
        localStorage.setItem(key, "1");
      } catch {
        // No storage: it is said again after a reload.
      }
      setHere(key);
    },
  };
}
