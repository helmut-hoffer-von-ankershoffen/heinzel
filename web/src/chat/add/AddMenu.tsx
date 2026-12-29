// The menu of the plus: a screenshot, files and photos, a folder, the camera, and the connectors. The second menu stands beside the
// first where there is room, and takes its place on a phone. The camera's file field stays after the menu closed, for an
// iPhone hands over what was taken only to a field that still stands in the page.
import {
  Blocks,
  Camera,
  ChevronLeft,
  ChevronRight,
  Folder,
  type LucideIcon,
  Mic,
  Paperclip,
  SquareDashedMousePointer,
} from "lucide-react";
import {
  type KeyboardEvent,
  lazy,
  type ReactNode,
  type RefObject,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { Button } from "@/components/ui/button";
import { type ToolPlace, usable, useToolPlaces } from "@/heinzel/places/places";
import { t } from "@/i18n";
import { ConnectorList } from "./ConnectorList";
import { filesAlone, hasCamera, oldApp, screenshotBy, takesWithSystemCamera } from "./device";
import { adding } from "./server";
import type { Adding } from "./types";

const CameraView = lazy(() => import("./CameraView"));
const FolderPicker = lazy(() => import("./FolderPicker"));

/** The menu waits this long to know its lines, so that none comes or goes while a finger is on its way. */
const KNOW_MS = 300;
/** From this width on the second menu stands beside the first. */
const BESIDE = 700;
const STOPS = 'button:not(:disabled), a[href], input:not([type="file"])';

/** The arrow keys go through a menu, and a letter goes to the next line that begins with it. */
function byKeys(event: KeyboardEvent<HTMLElement>, search?: HTMLInputElement | null): void {
  const items = [...event.currentTarget.querySelectorAll<HTMLElement>(STOPS)].filter((item) => item.offsetParent);
  const typing = document.activeElement instanceof HTMLInputElement;
  const at = items.indexOf(document.activeElement as HTMLElement);
  const letter = event.key.length === 1 && /\S/.test(event.key) && !event.metaKey && !event.ctrlKey && !event.altKey;
  let next: HTMLElement | null | undefined;
  if (event.key === "ArrowDown") next = items[(at + 1) % items.length];
  else if (event.key === "ArrowUp") next = items[(at - 1 + items.length) % items.length];
  else if (typing) return;
  else if (event.key === "Home") next = items[0];
  else if (event.key === "End") next = items.at(-1);
  else if (letter && search) {
    search.focus(); // the letter itself lands in the field
    return;
  } else if (letter)
    next = [...items.slice(at + 1), ...items.slice(0, at + 1)].find((item) =>
      (item.dataset.find ?? item.textContent ?? "").trim().toLowerCase().startsWith(event.key.toLowerCase()),
    );
  if (!next) return;
  event.preventDefault();
  next.focus();
}

function Line({
  sign: Sign,
  aside,
  children,
  ...props
}: { sign: LucideIcon; aside?: ReactNode; children: string } & React.ComponentProps<"button">) {
  return (
    <Button
      type="button"
      role="menuitem"
      variant="ghost"
      data-find={children}
      className="h-11 w-full justify-start gap-3 px-3 text-base font-normal aria-expanded:bg-accent sm:h-10 sm:text-sm pointer-coarse:h-11 [&_svg]:size-5 [&_svg]:text-icon"
      {...props}
    >
      <Sign aria-hidden="true" />
      <span className="flex-1 text-left">{children}</span>
      {aside}
    </Button>
  );
}

const Key = ({ mac, other }: { mac: string; other: string }) => (
  <kbd className="pl-6 font-sans text-muted-foreground text-xs">{/Mac/.test(navigator.platform) ? mac : other}</kbd>
);

export default function AddMenu({
  sessionId,
  name,
  open,
  picked,
  anchor,
  onClose,
  onChoose,
  onScreenshot,
  onFiles,
  onPick,
  onDone,
  onSpeak,
}: {
  sessionId: string;
  name: string;
  open: boolean;
  /** The connector picked for the next message. */
  picked: string | undefined;
  anchor: RefObject<HTMLButtonElement | null>;
  onClose: () => void;
  /** Open the system's own choice of files and photos. */
  onChoose: () => void;
  onScreenshot: () => void;
  onFiles: (files: File[]) => void;
  /** `isNew`: it was connected just now. */
  onPick: (place: ToolPlace, isNew?: boolean) => void;
  /** Something was picked, or nothing after all: writing goes on. */
  onDone: () => void;
  /** Where the field has no room for the microphone, it is here (ADR 0230). */
  onSpeak?: (() => void) | undefined;
}) {
  const [known, setKnown] = useState<{ takes: Adding | null; camera: boolean } | null>(null);
  const [view, setView] = useState<"camera" | "folder" | null>(null);
  const [connectors, setConnectors] = useState(false);
  const camera = useRef<HTMLInputElement>(null);
  const line = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const places = useToolPlaces(sessionId, open);
  useEffect(() => {
    if (!open) return setConnectors(false);
    let here = true;
    const takes = adding(sessionId).catch(() => null);
    const late = new Promise<null>((resolve) => setTimeout(() => resolve(null), KNOW_MS));
    void Promise.all([Promise.race([takes, late]), Promise.race([hasCamera(), late])]).then(([answer, has]) => {
      if (here) setKnown({ takes: answer, camera: has === true });
      // A slow hz: the menu is open without knowing, and learns it as soon as it is said.
      if (!answer) void takes.then((said) => here && said && setKnown({ takes: said, camera: has === true }));
    });
    return () => {
      here = false;
    };
  }, [open, sessionId]);

  const beside = window.innerWidth >= BESIDE;
  // On a phone the second menu takes the place of the first, and the focus goes along, there and back.
  const [slid, setSlid] = useState(false);
  useLayoutEffect(() => {
    if (!open || beside) return setSlid(false);
    if (connectors) setSlid(true);
    if (connectors) inner.current?.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    else if (slid) line.current?.focus({ preventScroll: true });
  }, [open, beside, connectors, slid]);

  const old = oldApp();
  const shot = screenshotBy();
  const takes = known?.takes;
  // Only a yes shows a line: until hz has said it, or when it can't, a photo taken here would go nowhere, and in an app
  // that asks for no camera the system's own menu behind these lines would end the app.
  const pictures = takes?.pictures === true;
  // hz says no to both with one reason: then a file goes nowhere either.
  const nothing = takes?.pictures === false && takes.folders === false && takes.pictures_why === takes.folders_why;
  const ready = places.data?.places.filter(usable).length;
  const why = new Set([
    old === "mac" && t("add.oldApp.mac"),
    pictures && filesAlone() && t("add.files.alone.why"),
    takes?.pictures === false && takes.pictures_why,
    takes?.folders === false && takes.folders_why,
  ]);
  why.delete(false);
  const list = (
    <ConnectorList
      sessionId={sessionId}
      picked={picked}
      search={search}
      back={
        beside ? null : (
          <Button
            type="button"
            variant="ghost"
            className="h-11 w-full justify-start gap-2 px-2 font-medium text-base"
            onClick={() => setConnectors(false)}
          >
            <ChevronLeft aria-hidden="true" />
            <span className="sr-only">{t("add.con.back")}: </span>
            {t("places.title")}
          </Button>
        )
      }
      onLeave={onClose}
      onPick={(place) => {
        onPick(place);
        onClose();
        onDone();
      }}
      onConnected={(place) => {
        // Back in the chat with what is new, ready to ask.
        onPick(place, true);
        onClose();
        onDone();
      }}
    />
  );
  return (
    <>
      <input
        ref={camera}
        type="file"
        hidden
        tabIndex={-1}
        aria-hidden="true"
        accept="image/*"
        capture="environment"
        onChange={(event) => {
          // The camera calls every photo the same, and that is no name.
          onFiles(
            [...(event.target.files ?? [])].map(
              (file) => new File([file], `${t("add.photo")}.jpg`, { type: file.type || "image/jpeg" }),
            ),
          );
          onDone();
        }}
      />
      {open && known && (
        // A press beside the menu closes it, and does nothing else.
        <div aria-hidden="true" className="fixed inset-0 z-(--layer-popover)" onPointerDown={onClose} />
      )}
      {open && known && (
        <AnchoredPopover
          anchor={anchor}
          side="above"
          align="start"
          into="first"
          role={connectors && !beside ? "dialog" : "menu"}
          aria-label={t(connectors && !beside ? "places.title" : "add.menu")}
          className={connectors && !beside ? "w-[min(26rem,calc(100vw-1rem))] scroll-pt-28" : "w-72"}
          onClose={() => (connectors ? setConnectors(false) : onClose())}
          onKeyDown={(event) => {
            if (event.key === "Tab" && !connectors) return onClose();
            if (event.key === "ArrowRight" && document.activeElement === line.current) return setConnectors(true);
            byKeys(event, connectors && !beside ? search.current : null);
          }}
        >
          {connectors && !beside ? (
            <div ref={inner} className="motion-safe:animate-in motion-safe:slide-in-from-right-4">
              {list}
            </div>
          ) : (
            <>
              {shot && pictures && (
                <Line
                  sign={SquareDashedMousePointer}
                  aside={shot === "phone" ? null : <Key mac="⇧⌘S" other="Ctrl Shift S" />}
                  onClick={() => {
                    onClose();
                    onScreenshot();
                  }}
                >
                  {t(shot === "phone" ? "add.shot.phone" : "add.shot")}
                </Line>
              )}
              {old !== "mac" && takes && !nothing && (
                <Line
                  sign={Paperclip}
                  aside={takesWithSystemCamera() ? null : <Key mac="⌘U" other="Ctrl U" />}
                  onClick={() => {
                    onClose();
                    onChoose();
                  }}
                >
                  {t(filesAlone() ? "add.files.alone" : "add.files")}
                </Line>
              )}
              {takes?.folders && (
                <Line
                  sign={Folder}
                  onClick={() => {
                    onClose();
                    setView("folder");
                  }}
                >
                  {t("add.folder")}
                </Line>
              )}
              {known.camera && pictures && (
                <Line
                  sign={Camera}
                  onClick={() => {
                    onClose();
                    if (!takesWithSystemCamera()) return setView("camera");
                    if (camera.current) camera.current.value = ""; // the same name again is a new photo
                    camera.current?.click();
                  }}
                >
                  {t("add.camera")}
                </Line>
              )}
              {onSpeak && (
                <Line
                  sign={Mic}
                  onClick={() => {
                    onClose();
                    onSpeak();
                  }}
                >
                  {t("voice.speak")}
                </Line>
              )}
              {!places.isError && (
                <Line
                  ref={line}
                  sign={Blocks}
                  aria-haspopup="dialog"
                  aria-expanded={connectors}
                  aside={
                    <>
                      {ready ? (
                        <span className="pl-6 text-muted-foreground text-xs">
                          {t("add.con.count", { count: ready })}
                        </span>
                      ) : null}
                      <ChevronRight aria-hidden="true" />
                    </>
                  }
                  onClick={() => setConnectors((shown) => !shown)}
                >
                  {t("places.title")}
                </Line>
              )}
              {[...why].map((words) => (
                <p key={String(words)} className="max-w-64 px-3 py-2 text-muted-foreground text-xs">
                  {words}
                </p>
              ))}
            </>
          )}
        </AnchoredPopover>
      )}
      {open && known && connectors && beside && (
        <AnchoredPopover
          anchor={line}
          side="right"
          into="first"
          role="dialog"
          aria-label={t("places.title")}
          className="w-[min(26rem,calc(100vw-1rem))] scroll-pt-14"
          onClose={() => setConnectors(false)}
          onKeyDown={(event) => {
            const typing = document.activeElement instanceof HTMLInputElement;
            if (event.key === "ArrowLeft" && !typing) return setConnectors(false);
            byKeys(event, search.current);
          }}
        >
          {list}
        </AnchoredPopover>
      )}
      {view && (
        <Suspense fallback={null}>
          {view === "camera" ? (
            <CameraView opener={anchor} onPhoto={(photo) => onFiles([photo])} onClose={() => setView(null)} />
          ) : (
            <FolderPicker sessionId={sessionId} name={name} opener={anchor} onClose={() => setView(null)} />
          )}
        </Suspense>
      )}
    </>
  );
}
