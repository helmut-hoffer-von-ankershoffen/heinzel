// The field of a chat: the words have the whole width of the box, one line high until one writes more. Under them one
// row: a plus at the left for a photo, a file, a folder or a connector, and at the right one round button, an arrow that
// sends or, while an answer comes, a square that stops it. What the plus opens, and what a paste or a drop needs, loads
// with its first use: the chat's first paint and the typing never wait for it.
import { ArrowUp, Blocks, Check, LoaderCircle, Mic, Plus, RotateCw, Square, X } from "lucide-react";
import {
  type ClipboardEvent,
  type KeyboardEvent,
  lazy,
  type MouseEvent,
  type ReactNode,
  type RefObject,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { SignLayer } from "@/chat/at/SignText";
import type { Sign } from "@/chat/at/signs";
import { useAt } from "@/chat/at/useAt";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { registerReloadHold } from "@/features/runtime/updates/work";
import { t } from "@/i18n";
import { isIOS } from "@/lib/browser";
import { cursorToEnd } from "@/lib/growingField";
import { cn } from "@/lib/utils";
import { usePasteLimit } from "../usePasteLimit";
import { useVoice } from "../voice/useVoice";
import { VoiceLine } from "../voice/VoiceLine";
import { AddedRow, useToldOnce } from "./AddedRow";
import { filesAlone, type ShotWay, screenshotBy } from "./device";
import { isNarrow, useJustMoved } from "./stepAside";
import { hasUnsent, setFirst, type Things, tilesOf } from "./things";

const loadMenu = () => import("./AddMenu");
const AddMenu = lazy(loadMenu);
const loadScreenshot = () => import("./screenshot");
const ScreenshotHelp = lazy(() => import("./ScreenshotHelp"));

export type SendButton = {
  /** Its name, and what a mouse that rests on it reads. */
  label: string;
  look?: "send" | "again" | "busy";
  /** It stands beside Stop: what is written here goes to the answer that is on its way. */
  beside?: boolean;
  disabled: boolean;
};

const carriesFiles = (data: DataTransfer | null) => !!data && [...data.types].includes("Files");

const inChat = (field: HTMLElement | null, at: Element | null) =>
  !!field && (field.closest("[data-chat]") ?? field).contains(at);

/** Files over the chat: a landing place appears on it, and a file let go beside it never takes the page away. */
function useDrop(field: RefObject<HTMLElement | null>, takes: boolean, onFiles: (data: DataTransfer) => void) {
  const [over, setOver] = useState<HTMLElement | null>(null);
  const files = useRef(onFiles);
  files.current = onFiles;
  useEffect(() => {
    const pane = field.current?.closest<HTMLElement>("[data-chat]");
    if (!pane || !takes) return;
    let leaving = 0;
    const move = (event: DragEvent) => {
      if (!event.dataTransfer || !carriesFiles(event.dataTransfer)) return;
      event.preventDefault();
      const here = event.target instanceof Node && pane.contains(event.target);
      event.dataTransfer.dropEffect = here ? "copy" : "none";
      // `dragover` comes all the time: when it stops, the file has left the window or was let go.
      window.clearTimeout(leaving);
      leaving = window.setTimeout(() => setOver(null), 250);
      setOver(here ? pane : null);
    };
    const drop = (event: DragEvent) => {
      if (!event.dataTransfer || !carriesFiles(event.dataTransfer)) return;
      event.preventDefault();
      window.clearTimeout(leaving);
      setOver(null);
      if (event.target instanceof Node && pane.contains(event.target)) files.current(event.dataTransfer);
    };
    window.addEventListener("dragover", move);
    window.addEventListener("drop", drop);
    return () => {
      window.clearTimeout(leaving);
      window.removeEventListener("dragover", move);
      window.removeEventListener("drop", drop);
    };
  }, [field, takes]);
  return over;
}

export function ChatField({
  sessionId,
  name,
  things,
  wordsOnly = false,
  input,
  id,
  label,
  value,
  signs,
  onSigns,
  maxLength,
  placeholder,
  disabled,
  onValue,
  onKeyDown,
  send,
  stop,
  sign,
}: {
  sessionId: string;
  /** The Heinzel one writes to. */
  name: string;
  things: Things;
  /** Nothing goes along with the words: the Heinzel lives on another computer (ADR 0243). */
  wordsOnly?: boolean;
  input: RefObject<HTMLTextAreaElement | null>;
  id: string;
  label: string;
  value: string;
  /** What the text points at with an "@". */
  signs: Sign[];
  /** The text and what it points at, after something was chosen from the list. */
  onSigns: (value: string, signs: Sign[]) => void;
  maxLength: number;
  placeholder: string;
  disabled: boolean;
  onValue: (value: string) => void;
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void;
  send: SendButton;
  /** An answer runs: the button stops it. */
  stop?: (() => void) | null;
  /** Stands under the words, before the round button: how full the chat is, and what it runs on. */
  sign?: ReactNode;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const plus = useRef<HTMLButtonElement>(null);
  const files = useRef<HTMLInputElement>(null);
  // `wanted`: the menu's code is asked for; it stays, for its pickers have to outlive the menu.
  const [wanted, setWanted] = useState(false);
  const [open, setOpen] = useState(false);
  // Where what is added goes: known with the first thing, and said once.
  const [goesTo, setGoesTo] = useState<string | null>(null);
  const { told, tell } = useToldOnce(goesTo);
  const { tiles, any, first } = things;
  const at = useAt(sessionId, input, value, signs, onSigns);
  const voice = useVoice({ sessionId, input, onValue });
  // A narrow field has one place at its end: the microphone's while there is nothing to send, and as long as it listens.
  const hasPlace = voice.active || !(stop || value.trim() || any);
  const speaks = voice.offered && hasPlace;
  // A second tap on Send must not start to listen, and one on the hook must not send words nobody has read.
  const tooEarlyToSpeak = useJustMoved(frame, hasPlace);
  const tooEarlyToSend = useJustMoved(frame, !voice.active);

  useEffect(() => {
    if (hasUnsent(sessionId)) void import("./carry").then(({ bringBack }) => bringBack(sessionId)).catch(() => {});
  }, [sessionId]);
  useEffect(() => {
    if (!any || goesTo !== null) return;
    let here = true;
    void import("./server")
      .then(({ adding }) => adding(sessionId))
      .then((takes) => here && setGoesTo(takes.goes_to))
      .catch(() => {});
    return () => {
      here = false;
    };
  }, [any, goesTo, sessionId]);
  // A reload brings back what hz has; what is still on its way would be lost.
  useEffect(() => registerReloadHold(() => tilesOf(sessionId).some((tile) => tile.state === "going")), [sessionId]);
  // Once a message with something in it has gone, the sentence has done its work.
  // biome-ignore lint/correctness/useExhaustiveDependencies: once for each message that took something along
  useEffect(() => {
    if (things.taken) tell();
  }, [things.taken]);

  const toField = useCallback(() => input.current?.focus({ preventScroll: true }), [input]);
  const add = useCallback(
    (files: File[]) => {
      if (files.length) void import("./carry").then(({ addFiles }) => addFiles(sessionId, files));
    },
    [sessionId],
  );
  /** The system's own choice: on an iPhone and iPad its small menu of photo library, camera and files. */
  const choose = () => {
    if (!files.current || disabled || wordsOnly) return;
    files.current.value = ""; // the same file may be picked again
    files.current.click();
  };
  /** By the keys, past the menu: only once hz has said yes, as the menu's own line. Else the menu says why not. */
  const chooseByKey = async () => {
    if (wordsOnly) return;
    const said = await import("./server").then(({ adding }) => adding(sessionId)).catch(() => null);
    if (said?.pictures || said?.folders) return choose();
    setWanted(true);
    setOpen(true);
  };
  // macOS lets the app see no screen yet: what goes all the same, and how to allow the rest.
  const [mayNot, setMayNot] = useState(false);
  const shoot = (way: ShotWay = "area") => {
    const by = screenshotBy();
    if (!by || disabled || wordsOnly) return;
    setMayNot(false);
    void loadScreenshot()
      .then(({ takeScreenshot }) => takeScreenshot(way, by !== "browser"))
      .then((shot) => {
        if (shot === "not-allowed") return setMayNot(true);
        if (shot && "file" in shot) add([shot.file]);
        else if (shot)
          void import("./carry").then(({ refuseThing }) => refuseThing(sessionId, t("add.shot"), shot.why, "picture"));
        toField();
      });
  };
  const press = useRef(shoot);
  press.current = shoot;
  useEffect(() => {
    const key = (event: globalThis.KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || !event.shiftKey || event.altKey || event.key.toLowerCase() !== "s")
        return;
      // With two chats on the page it is the one somebody writes in, and with the focus nowhere the first.
      const at = document.activeElement;
      const first = !at || at === document.body ? document.querySelector("[data-chat-field]") : null;
      if (event.repeat || !screenshotBy() || !(first ? first === frame.current : inChat(frame.current, at))) return;
      event.preventDefault();
      press.current();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const over = useDrop(frame, !disabled && !wordsOnly, (data) => {
    // A folder that is dropped comes without its place on the Mac, so it can't be read later: say how it goes.
    const folders = [...data.items].flatMap((item) => {
      const entry = item.kind === "file" ? item.webkitGetAsEntry?.() : null;
      return entry?.isDirectory ? [entry.name] : [];
    });
    if (folders.length)
      void import("./carry").then(({ refuseThing }) => {
        for (const folder of folders) refuseThing(sessionId, folder, t("add.no.folder"));
      });
    add([...data.files].filter((file) => !folders.includes(file.name)));
    toField();
  });
  const tooLong = usePasteLimit(maxLength, value);
  const paste = (event: ClipboardEvent) => {
    if (tooLong.refused(event) || wordsOnly) return;
    const files = [...event.clipboardData.files];
    // Text copied from a document brings a picture of itself along: then the words are meant.
    if (!files.length || event.clipboardData.types.includes("text/plain")) return;
    event.preventDefault();
    add(
      files.map((file) =>
        /^image\.\w+$/.test(file.name)
          ? new File([file], `${t("add.pasted")}${file.name.slice(5)}`, { type: file.type })
          : file,
      ),
    );
  };

  const note =
    goesTo === null || told
      ? ""
      : [
          goesTo ? t("add.goesTo", { who: goesTo }) : t("add.staysHere", { name }),
          tiles.some((tile) => tile.kind === "picture") ? t("add.placeOut") : "",
        ]
          .filter(Boolean)
          .join(" ");
  const Sign = send.look === "again" ? RotateCw : send.look === "busy" ? LoaderCircle : ArrowUp;

  return (
    <>
      <input
        ref={files}
        type="file"
        hidden
        multiple
        tabIndex={-1}
        aria-hidden="true"
        // Without an image type an iPhone leaves out its photo library, and with one its menu offers the camera.
        // `application/octet-stream` is any file there.
        accept={isIOS() ? `${filesAlone() ? "" : "image/*,"}application/octet-stream` : undefined}
        onChange={(event) => {
          add([...(event.target.files ?? [])]);
          toField();
        }}
      />
      {wanted && (
        <Suspense fallback={null}>
          <AddMenu
            sessionId={sessionId}
            name={name}
            open={open}
            picked={first?.place}
            anchor={plus}
            onClose={() => setOpen(false)}
            onChoose={choose}
            onScreenshot={() => shoot()}
            onFiles={add}
            onPick={({ place, name: called }, isNew) => setFirst(sessionId, { place, name: called, isNew })}
            onDone={toField}
            onSpeak={voice.offered && !speaks && !disabled && isNarrow(frame.current) ? voice.start : undefined}
          />
        </Suspense>
      )}
      {mayNot && (
        <Suspense fallback={null}>
          <ScreenshotHelp opener={plus} onWindow={() => shoot("window")} onClose={() => setMayNot(false)} />
        </Suspense>
      )}
      {/* biome-ignore lint/a11y/noStaticElementInteractions: the text field is the control; the box only takes the press beside it */}
      {/* biome-ignore lint/a11y/useKeyWithClickEvents: the keyboard reaches the text field itself */}
      <div
        // The field keeps the focus, and a phone its keyboard, while the press goes down.
        onMouseDown={(event) => isEmptyPart(event) && event.preventDefault()}
        onClick={(event) => {
          const field = input.current;
          if (!field || !isEmptyPart(event) || document.activeElement === field) return;
          toField();
          cursorToEnd(field);
        }}
        ref={frame}
        data-chat-field=""
        className="@container flex min-h-0 min-w-0 flex-col rounded-3xl border border-border bg-input transition-colors has-[textarea:focus-visible]:border-foreground"
      >
        <AddedRow sessionId={sessionId} tiles={tiles} note={note} onUnderstood={tell} onEmptied={toField} />
        {first && (
          // Where it and the words don't both fit, it scrolls. It reaches 6 px over the words, for a finger on its button.
          <div className="-mb-1.5 flex min-h-0 flex-wrap items-center gap-x-2 gap-y-1 overflow-y-auto px-1.5 py-1.5">
            <span className="flex min-w-0 items-center gap-1.5 rounded-full bg-accent py-0.5 pr-0.5 pl-2.5 text-accent-foreground text-sm">
              <Blocks aria-hidden="true" className="size-4 shrink-0" />
              <span className="truncate">{t("add.con.with", { name: first.name })}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={t("add.con.without", { name: first.name })}
                title={t("add.con.without", { name: first.name })}
                // z-1: the message field below comes later and would take the lower edge of what a finger may meet.
                className="relative z-1 size-7 rounded-full after:absolute after:-inset-2 after:content-['']"
                onClick={() => {
                  setFirst(sessionId, null);
                  toField();
                }}
              >
                <X aria-hidden="true" />
              </Button>
            </span>
            {first.isNew && (
              <p role="status" className="px-1.5 text-sm">
                {t("add.con.there", { name: first.name })}
              </p>
            )}
          </div>
        )}
        {voice.offered && <VoiceLine voice={voice} />}
        {/* Two rows by wrapping, always, so that nothing jumps while one writes. Only where hardly any height is left (a
            phone in landscape with its keyboard) and the words keep 12rem, they stand in one. */}
        <div className="flex shrink-0 flex-wrap items-end">
          <label htmlFor={id} className="sr-only">
            {label}
          </label>
          {!wordsOnly && at.list}
          {/* items-start: a stretched field would never measure less than it was, and stay tall once it is sent. */}
          <div className="relative flex min-w-0 grow-999 basis-full items-start in-data-low-writing:basis-48">
            <StableTextarea
              {...at.field}
              id={id}
              ref={input}
              rows={1}
              grows
              data-focus-ring="parent"
              className={cn(
                "min-w-0 flex-1 resize-none border-0 bg-transparent px-3.5 pt-2.75 pb-1 text-base leading-5.5 outline-none placeholder:truncate in-data-low-writing:min-h-11",
                signs.length > 0 && "text-transparent caret-foreground",
              )}
              value={value}
              maxLength={maxLength}
              placeholder={placeholder}
              disabled={disabled}
              onValue={onValue}
              onKeyDown={(event) => {
                if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key === "u") {
                  event.preventDefault();
                  if (!event.repeat) void chooseByKey();
                } else if (wordsOnly || !at.press(event)) onKeyDown(event);
              }}
              onPaste={paste}
            />
            {signs.length > 0 && <SignLayer field={input} text={value} signs={signs} />}
          </div>
          <div className="flex min-w-0 grow cursor-text items-center">
            {!wordsOnly && (
              <Button
                type="button"
                ref={plus}
                variant="ghost"
                size="icon"
                aria-label={t("add.open")}
                title={t("add.open")}
                aria-haspopup="menu"
                aria-expanded={open}
                disabled={disabled}
                className="size-11 shrink-0 rounded-full [&_svg]:size-6"
                onPointerEnter={() => void loadMenu()}
                onFocus={() => void loadMenu()}
                onClick={() => {
                  void loadScreenshot(); // the app and the browser want the press to be a moment ago
                  setWanted(true);
                  setOpen((shown) => !shown);
                }}
              >
                <Plus aria-hidden="true" className={cn("transition-transform duration-150", open && "rotate-45")} />
              </Button>
            )}
            <div className="grow" />
            {sign}
            {voice.offered && (
              <Round
                type="button"
                quiet={voice.state.at !== "listening"}
                label={t(voice.state.at === "listening" ? "voice.done" : "voice.speak")}
                disabled={voice.active ? voice.state.at !== "listening" : disabled}
                className={cn(!speaks && "@max-[33rem]:hidden")}
                onClickCapture={tooEarlyToSpeak}
                onClick={voice.state.at === "listening" ? voice.finish : voice.start}
              >
                {voice.state.at === "listening" ? (
                  <Check aria-hidden="true" className="size-5" />
                ) : (
                  <Mic aria-hidden="true" className="size-5" />
                )}
              </Round>
            )}
            {stop ? (
              <Round
                type="button"
                label={t("chat.stop")}
                // The second click of a double-click on Send lands here, and means nothing.
                onClick={(event) => {
                  if (event.detail < 2) stop();
                }}
              >
                <Square aria-hidden="true" className="size-3 fill-current" />
              </Round>
            ) : null}
            {(!stop || send.beside) && (
              <Round
                type="submit"
                label={send.label}
                title={things.ready ? send.label : t("add.wait")}
                disabled={send.disabled}
                onClickCapture={tooEarlyToSend}
                className={cn(speaks && "@max-[33rem]:hidden")}
              >
                <Sign aria-hidden="true" className={cn("size-5", send.look === "busy" && "animate-spin")} />
              </Round>
            )}
          </div>
        </div>
      </div>
      {tooLong.line}
      {over &&
        createPortal(
          <div
            data-drop-place=""
            className="pointer-events-none absolute inset-2 z-(--layer-popover) grid place-items-center rounded-2xl border-2 border-foreground border-dashed bg-background/90"
          >
            <p className="flex flex-col items-center gap-1 p-4 text-center">
              <Plus aria-hidden="true" className="size-8" />
              <span className="font-semibold text-lg">{t("add.drop")}</span>
              <span className="text-sm text-muted-foreground">{t("add.dropFor", { name })}</span>
            </p>
          </div>,
          over,
        )}
    </>
  );
}

/** Whether a press met nothing in the box: no button, no words, nothing that opens from it. What stands around it, as
 *  the panel of the workspace, does not count. */
function isEmptyPart({ target, currentTarget }: MouseEvent<HTMLElement>) {
  if (!(target instanceof Element) || !currentTarget.contains(target)) return false;
  const met = target.closest("button, textarea, li, p, span, dialog, [role]");
  return !met || !currentTarget.contains(met);
}

/** One round button at the end of the field, 44 px to press; the disc is what one sees. */
function Round({
  label,
  title = label,
  quiet = false,
  className,
  children,
  ...props
}: {
  type: "button" | "submit";
  label: string;
  title?: string;
  disabled?: boolean;
  /** Without a disc of its own: it is not what one presses to send. */
  quiet?: boolean;
  className?: string;
  onClick?: (event: MouseEvent) => void;
  onClickCapture?: (event: MouseEvent) => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      {...props}
      variant="ghost"
      size="icon"
      aria-label={label}
      title={title}
      className={cn("group size-11 shrink-0 rounded-full hover:bg-transparent disabled:opacity-100", className)}
    >
      <span
        className={cn(
          "grid size-9 place-items-center rounded-full transition-colors",
          quiet
            ? "text-icon group-hover:bg-accent"
            : props.disabled
              ? "bg-muted text-muted-foreground"
              : "bg-foreground text-background group-hover:inset-ring group-hover:inset-ring-background/40",
        )}
      >
        {children}
      </span>
    </Button>
  );
}
