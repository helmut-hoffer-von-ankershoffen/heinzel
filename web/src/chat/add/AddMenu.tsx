// The menu of the plus: a screenshot, files and photos, a folder, the camera, where one is, and the connectors.
// The second menu, of the place or of the connectors, stands beside the first where there is room, and takes its place on
// a phone. The camera's file field stays after the menu closed, for an iPhone hands over what was taken only to a field
// that still stands in the page.
import {
  Blocks,
  Camera,
  ChevronLeft,
  ChevronRight,
  Folder,
  Mic,
  Paperclip,
  SquareDashedMousePointer,
} from "lucide-react";
import {
  type KeyboardEvent,
  lazy,
  type RefObject,
  Suspense,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { usePlaces } from "@/api/queries";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { Button } from "@/components/ui/button";
import { type ToolPlace, usable, useToolPlaces } from "@/heinzel/places/places";
import { t } from "@/i18n";
import { ConnectorList } from "./ConnectorList";
import { filesAlone, hasCamera, oldApp, screenshotBy, takesWithSystemCamera } from "./device";
import { MenuLine } from "./MenuLine";
import { PlaceLine } from "./PlaceLine";
import { PlacePage } from "./PlacePage";
import { adding } from "./server";
import type { Adding } from "./types";

const CameraView = lazy(() => import("./CameraView"));
const FolderPicker = lazy(() => import("./FolderPicker"));

/** The menu waits this long to know its lines, so that none comes or goes while a finger is on its way. */
const KNOW_MS = 300;
/** From this width on the second menu stands beside the first. */
const BESIDE = 700;
type Second = "connectors" | "place";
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
  const [second, setSecond] = useState<Second | null>(null);
  const camera = useRef<HTMLInputElement>(null);
  const line = useRef<HTMLButtonElement>(null);
  const placeLine = useRef<HTMLButtonElement>(null);
  const lineOf = { connectors: line, place: placeLine };
  const search = useRef<HTMLInputElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const places = useToolPlaces(sessionId, open);
  const { refetch: whereNow } = usePlaces(open);
  useEffect(() => {
    if (!open) return setSecond(null);
    let here = true;
    const takes = adding(sessionId).catch(() => null);
    const late = new Promise<null>((resolve) => setTimeout(() => resolve(null), KNOW_MS));
    const where = Promise.race([whereNow({ cancelRefetch: false }), late]);
    void Promise.all([Promise.race([takes, late]), Promise.race([hasCamera(), late]), where]).then(([answer, has]) => {
      if (here) setKnown({ takes: answer, camera: has === true });
      // A slow hz: the menu is open without knowing, and learns it as soon as it is said.
      if (!answer) void takes.then((said) => here && said && setKnown({ takes: said, camera: has === true }));
    });
    return () => {
      here = false;
    };
  }, [open, sessionId, whereNow]);

  const beside = window.innerWidth >= BESIDE;
  // On a phone the second menu takes the place of the first, and the focus goes along, there and back.
  const [slid, setSlid] = useState<Second | null>(null);
  useLayoutEffect(() => {
    if (!open || beside) return setSlid(null);
    if (second) setSlid(second);
    if (second) inner.current?.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    else if (slid) (slid === "place" ? placeLine : line).current?.focus({ preventScroll: true });
  }, [open, beside, second, slid]);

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
  const title = t(second === "place" ? "add.place.on" : "places.title");
  const back = beside ? null : (
    <Button
      type="button"
      variant="ghost"
      className="h-11 w-full justify-start gap-2 px-2 font-medium text-base"
      onClick={() => setSecond(null)}
    >
      <ChevronLeft aria-hidden="true" />
      <span className="sr-only">{t("add.con.back")}: </span>
      {title}
    </Button>
  );
  const list =
    second === "place" ? (
      <PlacePage back={back} onStopped={() => setSecond(null)} />
    ) : (
      <ConnectorList
        sessionId={sessionId}
        picked={picked}
        search={search}
        back={back}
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
          role={second && !beside ? "dialog" : "menu"}
          aria-label={second && !beside ? title : t("add.menu")}
          className={
            second && !beside ? "w-[min(26rem,calc(100vw-1rem))] scroll-pt-28" : "w-[min(22rem,calc(100vw-1rem))] sm:w-80"
          }
          onClose={() => (second ? setSecond(null) : onClose())}
          onKeyDown={(event) => {
            if (event.key === "Tab" && !second) return onClose();
            if (event.key === "ArrowRight" && document.activeElement === line.current) return setSecond("connectors");
            if (
              event.key === "ArrowRight" &&
              document.activeElement === placeLine.current &&
              placeLine.current?.ariaHasPopup
            )
              return setSecond("place");
            byKeys(event, second && !beside ? search.current : null);
          }}
        >
          {second && !beside ? (
            <div ref={inner} className="motion-safe:animate-in motion-safe:slide-in-from-right-4">
              {list}
            </div>
          ) : (
            <>
              {shot && pictures && (
                <MenuLine
                  sign={SquareDashedMousePointer}
                  aside={shot === "phone" ? null : <Key mac="⇧⌘S" other="Ctrl Shift S" />}
                  onClick={() => {
                    onClose();
                    onScreenshot();
                  }}
                >
                  {t(shot === "phone" ? "add.shot.phone" : "add.shot")}
                </MenuLine>
              )}
              {old !== "mac" && takes && !nothing && (
                <MenuLine
                  sign={Paperclip}
                  aside={takesWithSystemCamera() ? null : <Key mac="⌘U" other="Ctrl U" />}
                  onClick={() => {
                    onClose();
                    onChoose();
                  }}
                >
                  {t(filesAlone() ? "add.files.alone" : "add.files")}
                </MenuLine>
              )}
              {takes?.folders && (
                <MenuLine
                  sign={Folder}
                  onClick={() => {
                    onClose();
                    setView("folder");
                  }}
                >
                  {t("add.folder")}
                </MenuLine>
              )}
              {known.camera && pictures && (
                <MenuLine
                  sign={Camera}
                  onClick={() => {
                    onClose();
                    if (!takesWithSystemCamera()) return setView("camera");
                    if (camera.current) camera.current.value = ""; // the same name again is a new photo
                    camera.current?.click();
                  }}
                >
                  {t("add.camera")}
                </MenuLine>
              )}
              {onSpeak && (
                <MenuLine
                  sign={Mic}
                  onClick={() => {
                    onClose();
                    onSpeak();
                  }}
                >
                  {t("voice.speak")}
                </MenuLine>
              )}
              <PlaceLine
                line={placeLine}
                open={second === "place"}
                onOpen={() => setSecond((shown) => (shown === "place" ? null : "place"))}
              />
              {!places.isError && (
                <MenuLine
                  ref={line}
                  sign={Blocks}
                  aria-haspopup="dialog"
                  aria-expanded={second === "connectors"}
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
                  onClick={() => setSecond((shown) => (shown === "connectors" ? null : "connectors"))}
                >
                  {t("places.title")}
                </MenuLine>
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
      {open && known && second && beside && (
        <AnchoredPopover
          key={second}
          anchor={lineOf[second]}
          side="right"
          into="first"
          role="dialog"
          aria-label={title}
          className="w-[min(26rem,calc(100vw-1rem))] scroll-pt-14"
          onClose={() => setSecond(null)}
          onKeyDown={(event) => {
            const typing = document.activeElement instanceof HTMLInputElement;
            if (event.key === "ArrowLeft" && !typing) return setSecond(null);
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
