import { AnchoredPopover } from "@/components/AnchoredPopover";
// A terminal workspace tab: the user's login shell on this machine, through the web head's
// /api/terminal WebSocket (ADR 0048). Tabs each run their own shell and stay alive while hidden; full screen covers the
// screen and the chat. Closing a tab or the panel hangs its shell up.
import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { Check, ChevronRight, Ellipsis, Maximize2, Minimize2, Pencil, Plus, RotateCcw, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { token } from "@/api/token";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { connectTerminal, followSize, InputLine } from "@/lib/terminal";
import { followTerminalTheme, terminalTheme } from "@/lib/terminalTheme";
import { cn } from "@/lib/utils";
import { desktopState } from "@/notifications/desktop";

type CursorStyle = "block" | "bar" | "underline";
type Options = { cursorStyle: CursorStyle; cursorBlink: boolean; copyOnSelect: boolean; scrollback: number };
const DEFAULTS: Options = { cursorStyle: "block", cursorBlink: true, copyOnSelect: false, scrollback: 10_000 };
const OPTIONS = "hz.terminal.options";

function loadOptions(): Options {
  try {
    return { ...DEFAULTS, ...(JSON.parse(localStorage.getItem(OPTIONS) ?? "{}") as Partial<Options>) };
  } catch {
    return DEFAULTS;
  }
}

const NAMES = "hz.terminal.names";

/** The names the person gave tabs, by tab number, remembered in this browser profile. */
function loadNames(): Record<number, string> {
  try {
    const raw: unknown = JSON.parse(localStorage.getItem(NAMES) ?? "{}");
    if (typeof raw !== "object" || raw === null) return {};
    return Object.fromEntries(
      Object.entries(raw).filter(([, name]) => typeof name === "string" && name.length > 0 && name.length <= 40),
    );
  } catch {
    return {};
  }
}

function saveName(id: number, name: string | undefined) {
  try {
    const names = loadNames();
    if (name) names[id] = name;
    else delete names[id];
    localStorage.setItem(NAMES, JSON.stringify(names));
  } catch {
    // Not remembered.
  }
}

type Tab = { id: number; title: string; custom?: string; agentTitle?: string; notice?: string; status?: string };
/** The name a tab shows: the one the person gave it, else what the running program says, else the numbered default. */
const tabName = (tab: Tab) => tab.custom || tab.agentTitle || tab.title;

/** Phones and tablets: a touch screen is the primary pointer. A desktop with a keyboard has its own Esc, Tab and arrows. */
function useTouchPrimary(): boolean {
  const query = "(pointer: coarse)";
  const read = () => typeof window.matchMedia === "function" && window.matchMedia(query).matches;
  const [touch, setTouch] = useState(read);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const list = window.matchMedia(query);
    const update = () => setTouch(list.matches);
    update();
    list.addEventListener?.("change", update);
    return () => list.removeEventListener?.("change", update);
  }, []);
  return touch;
}

type Props = { onClose: () => void; full: boolean; onToggleFull: () => void; onActivate?: () => void };

export function TerminalPanel({ onClose, full, onToggleFull, onActivate }: Props) {
  const [tabs, setTabs] = useState<Tab[]>(() => [{ id: 1, title: t("terminal.title"), custom: loadNames()[1] }]);
  const [active, setActive] = useState(1);
  const [options, setOptions] = useState<Options>(loadOptions);
  const [renaming, setRenaming] = useState<number | null>(null);
  const press = useRef(0);
  const nextId = useRef(2);
  const panelRef = useRef<HTMLElement>(null);
  const change = (patch: Partial<Options>) =>
    setOptions((current) => {
      const next = { ...current, ...patch };
      try {
        localStorage.setItem(OPTIONS, JSON.stringify(next));
      } catch {
        // Not remembered.
      }
      return next;
    });
  const add = () => {
    const id = nextId.current++;
    setTabs((current) => [...current, { id, title: `${t("terminal.title")} ${id}`, custom: loadNames()[id] }]);
    setActive(id);
  };
  const rename = (id: number, name: string) => {
    const custom = name.trim().slice(0, 40) || undefined;
    saveName(id, custom);
    updateTab(id, { custom });
  };
  const updateTab = (id: number, patch: Partial<Tab>) =>
    setTabs((current) => current.map((tab) => (tab.id === id ? { ...tab, ...patch } : tab)));
  const close = (id: number) => {
    const rest = tabs.filter((tab) => tab.id !== id);
    const last = rest.at(-1);
    if (!last) {
      onClose();
      return;
    }
    setTabs(rest);
    if (active === id) setActive(last.id);
  };
  return (
    <section ref={panelRef} aria-label={t("terminal.title")} className="flex h-full min-h-0 flex-col bg-background">
      <div className="flex h-10 shrink-0 items-center gap-1 px-3">
        <div
          role="tablist"
          aria-label={t("terminal.tabs")}
          className="flex min-w-0 items-center gap-0.5 overflow-x-auto"
        >
          {tabs.map((tab) => (
            <div
              key={tab.id}
              className={cn(
                "flex shrink-0 items-center rounded-lg text-sm",
                tab.id === active ? "bg-accent text-foreground" : "text-muted-foreground hover:bg-accent/60",
              )}
            >
              {renaming === tab.id ? (
                <input
                  // biome-ignore lint/a11y/noAutofocus: the field appears on request and takes the typing at once
                  autoFocus
                  aria-label={t("terminal.renameField")}
                  defaultValue={tabName(tab)}
                  maxLength={40}
                  onFocus={(event) => event.currentTarget.select()}
                  onKeyDown={(event) => {
                    if (event.key === "Escape") {
                      event.currentTarget.dataset.cancelled = "true";
                      setRenaming(null);
                    }
                    if (event.key === "Enter") event.currentTarget.blur();
                  }}
                  onBlur={(event) => {
                    // Empty brings back the automatic name; Escape has already closed the field without saving.
                    if (!event.currentTarget.dataset.cancelled) rename(tab.id, event.currentTarget.value);
                    setRenaming(null);
                  }}
                  className="mx-1 my-0.5 w-32 rounded-md border border-border bg-background px-2 py-0.5 text-sm"
                />
              ) : (
                <button
                  type="button"
                  role="tab"
                  aria-selected={tab.id === active}
                  onClick={() => {
                    setActive(tab.id);
                    updateTab(tab.id, { notice: undefined });
                  }}
                  onDoubleClick={() => setRenaming(tab.id)}
                  // A long press renames on a touch screen, where a double tap zooms or does nothing.
                  onPointerDown={(event) => {
                    if (event.pointerType === "mouse") return;
                    window.clearTimeout(press.current);
                    press.current = window.setTimeout(() => setRenaming(tab.id), 600);
                  }}
                  onPointerUp={() => window.clearTimeout(press.current)}
                  onPointerLeave={() => window.clearTimeout(press.current)}
                  onPointerCancel={() => window.clearTimeout(press.current)}
                  onKeyDown={(event) => event.key === "F2" && setRenaming(tab.id)}
                  className="px-3.5 py-1 select-none [-webkit-touch-callout:none]"
                >
                  {tabName(tab)}
                  {tab.status && <span className="ml-2 text-xs text-muted-foreground">{tab.status}</span>}
                  {tab.notice && (
                    <span
                      role="img"
                      aria-label={t("terminal.attention")}
                      title={tab.notice}
                      className="ml-2 inline-block size-2 rounded-full bg-primary"
                    />
                  )}
                </button>
              )}
              {tab.id === active && renaming !== tab.id && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setRenaming(tab.id)}
                  aria-label={t("terminal.renameTab", { title: tabName(tab) })}
                  title={t("terminal.rename")}
                  className="mr-0.5 size-6 opacity-60 hover:opacity-100"
                >
                  <Pencil aria-hidden className="size-3" />
                </Button>
              )}
              {tabs.length > 1 && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => close(tab.id)}
                  aria-label={t("terminal.closeTab", { title: tabName(tab) })}
                  title={t("terminal.closeTab", { title: tabName(tab) })}
                  className="mr-1 size-6 opacity-60 hover:opacity-100"
                >
                  <X aria-hidden className="size-3" />
                </Button>
              )}
            </div>
          ))}
        </div>
        <Button
          variant="ghost"
          size="icon"
          onClick={add}
          aria-label={t("terminal.newTab")}
          title={t("terminal.newTab")}
        >
          <Plus aria-hidden />
        </Button>
        <div className="ml-auto flex items-center text-muted-foreground">
          <OptionsMenu
            options={options}
            onChange={change}
            onRename={() => setRenaming(active)}
            onCloseTab={() => close(active)}
          />
          <Button
            variant="ghost"
            size="icon"
            onClick={onToggleFull}
            aria-pressed={full}
            aria-label={full ? t("terminal.exitFull") : t("terminal.full")}
            title={full ? t("terminal.exitFull") : t("terminal.full")}
          >
            {full ? <Minimize2 aria-hidden /> : <Maximize2 aria-hidden />}
          </Button>
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label={t("terminal.close")}
            title={t("terminal.close")}
          >
            <X aria-hidden />
          </Button>
        </div>
      </div>
      <div className="relative min-h-0 flex-1">
        {tabs.map((tab) => (
          <TerminalView
            key={tab.id}
            active={tab.id === active}
            full={full}
            options={options}
            onTitle={(title) =>
              updateTab(tab.id, {
                title: title || (tab.id === 1 ? t("terminal.title") : `${t("terminal.title")} ${tab.id}`),
              })
            }
            onAgentTitle={(agentTitle) => updateTab(tab.id, { agentTitle })}
            onNotice={(notice) => {
              updateTab(tab.id, { notice });
              const hidden = tab.id !== active || !document.hasFocus() || !!panelRef.current?.closest("[hidden]");
              if (hidden && desktopState() === "on") {
                try {
                  const notification = new Notification(tabName(tab), { body: notice });
                  notification.onclick = () => {
                    window.focus();
                    onActivate?.();
                    setActive(tab.id);
                    updateTab(tab.id, { notice: undefined });
                    notification.close();
                  };
                } catch {
                  // The in-app indicator remains available when desktop delivery fails.
                }
              }
            }}
            onStatus={(status) =>
              updateTab(tab.id, {
                status,
                ...(/^(waiting|blocked)$/i.test(status.trim()) ? { notice: status } : {}),
              })
            }
          />
        ))}
      </div>
    </section>
  );
}

type State = "connecting" | "open" | "closed";
/** How long the shell is silent after its last output before it counts as waiting at the prompt. */
export const READY_QUIET_MS = 250;
/** A shell that says nothing at all is taken as ready after this long. */
export const READY_FALLBACK_MS = 3000;

/** One shell in one tab; it keeps running while another tab is shown. */
function TerminalView({
  active,
  full,
  options,
  onTitle,
  onAgentTitle,
  onNotice,
  onStatus,
}: {
  active: boolean;
  full: boolean;
  options: Options;
  onTitle: (title: string) => void;
  onAgentTitle: (title: string | undefined) => void;
  onNotice: (notice: string) => void;
  onStatus: (status: string) => void;
}) {
  const callbacks = useRef({ onTitle, onAgentTitle, onNotice, onStatus });
  callbacks.current = { onTitle, onAgentTitle, onNotice, onStatus };
  const host = useRef<HTMLDivElement>(null);
  const terminalRef = useRef<Terminal | null>(null);
  const refitRef = useRef<(() => void) | null>(null);
  const senderRef = useRef<((text: string) => void) | null>(null);
  const lineRef = useRef<InputLine | null>(null);
  const copyOnSelect = useRef(options.copyOnSelect);
  const initial = useRef(options);
  const touch = useTouchPrimary();
  const [state, setState] = useState<State>("connecting");
  // The shell has drawn its prompt: commands typed for the person wait until then, or the line is echoed twice and
  // the shell prints a stray `%` for output that had no newline.
  const [ready, setReady] = useState(false);
  const [reason, setReason] = useState("");
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    const element = host.current;
    if (!element) return;
    // A new shell per generation; "Restart" bumps it.
    void generation;
    const { copyOnSelect: _copy, ...settings } = initial.current;
    const terminal = new Terminal({
      theme: terminalTheme(),
      fontFamily: 'ui-monospace, "SF Mono", Menlo, Monaco, monospace',
      fontSize: 13,
      lineHeight: 1.2,
      allowProposedApi: false,
      ...settings,
    });
    const fit = new FitAddon();
    terminal.loadAddon(fit);
    terminal.open(element);
    terminalRef.current = terminal;
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    const line = new InputLine(); // this shell's own: a restart begins with an empty one
    lineRef.current = line;
    const socket = new WebSocket(`${scheme}://${window.location.host}/api/terminal`);
    socket.binaryType = "arraybuffer";
    const encoder = new TextEncoder();
    const follower = followSize(element, terminal, fit, (cols, rows) => {
      if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ resize: [cols, rows] }));
    });
    refitRef.current = follower.refit;
    let quiet: ReturnType<typeof setTimeout> | undefined;
    // Ready when the shell has said something and then been quiet for a moment (its prompt); a shell that never
    // speaks is ready after a while, so a command is never held back for good.
    const settle = (after: number) => {
      clearTimeout(quiet);
      quiet = setTimeout(() => setReady(true), after);
    };
    socket.onopen = () => {
      setReady(false);
      settle(READY_FALLBACK_MS);
      socket.send(JSON.stringify({ token: token() ?? "" }));
      senderRef.current = (text) => {
        if (socket.readyState === WebSocket.OPEN) socket.send(encoder.encode(text));
      };
      setState("open");
      follower.refit();
    };
    socket.onmessage = (event) => {
      if (event.data instanceof ArrayBuffer) {
        terminal.write(new Uint8Array(event.data));
        settle(READY_QUIET_MS);
      } else if (typeof event.data === "string") {
        try {
          const message: unknown = JSON.parse(event.data);
          if (typeof message === "object" && message !== null && "agent_title" in message) {
            const title: unknown = message.agent_title;
            if (title === null || typeof title === "string") callbacks.current.onAgentTitle(title ?? undefined);
          }
        } catch {
          // Ignore malformed control messages.
        }
      }
    };
    socket.onclose = (event) => {
      clearTimeout(quiet);
      setReady(false);
      senderRef.current = null;
      callbacks.current.onStatus("");
      callbacks.current.onTitle("");
      callbacks.current.onAgentTitle(undefined);
      setState("closed");
      setReason(event.reason);
    };
    const typed = terminal.onData((data) => {
      line.typed(data);
      if (socket.readyState === WebSocket.OPEN) socket.send(encoder.encode(data));
    });
    const titled = terminal.onTitleChange((title) =>
      callbacks.current.onTitle(
        Array.from(title)
          .filter((char) => {
            const code = char.codePointAt(0) ?? 0;
            return (
              code >= 32 &&
              !(code >= 127 && code <= 159) &&
              ![0x200e, 0x200f].includes(code) &&
              !(code >= 0x202a && code <= 0x202e) &&
              !(code >= 0x2066 && code <= 0x2069)
            );
          })
          .join("")
          .trim()
          .slice(0, 240),
      ),
    );
    const notice9 = terminal.parser.registerOscHandler(9, (message) => {
      if (!message || /^\d+;/.test(message)) return false;
      callbacks.current.onNotice(message.slice(0, 240));
      return true;
    });
    const notice777 = terminal.parser.registerOscHandler(777, (message) => {
      if (!message.startsWith("notify;")) return false;
      callbacks.current.onNotice(message.slice(7, 247).replace(";", ": "));
      return true;
    });
    let programState = "";
    const programRecords = new Map<string, string>();
    const program = terminal.parser.registerOscHandler(7501, (message) => {
      if (message === "?") {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(
            encoder.encode("\x1b]7501;?:states=idle,working,done,blocked,error:kinds=permission,question,auth\x1b\\"),
          );
        }
        return true;
      }
      if (message.length > 4096) return false;
      const fields = Object.fromEntries(
        message.split(":").map((entry) => {
          const split = entry.indexOf("=");
          return split < 0 ? ["", ""] : [entry.slice(0, split), entry.slice(split + 1)];
        }),
      );
      const id = fields.id ?? "";
      if (id.length > 128 || (id && !/^[A-Za-z0-9_.+-]{1,32}(\/[A-Za-z0-9_.+-]{1,32}){0,7}$/.test(id))) return false;
      if (!["idle", "working", "done", "blocked", "error", "clear"].includes(fields.state ?? "")) return false;
      const state = fields.state ?? "";
      if (state === "clear") {
        for (const key of programRecords.keys())
          if (!id || key === id || key.startsWith(`${id}/`)) programRecords.delete(key);
      } else {
        programRecords.delete(id);
        programRecords.set(id, state);
        if (programRecords.size > 256) programRecords.delete(programRecords.keys().next().value ?? "");
      }
      const priority = ["blocked", "error", "working", "done", "idle"];
      const shown = priority.find((candidate) => [...programRecords.values()].includes(candidate)) ?? "";
      if (shown !== programState) {
        programState = shown;
        const labels: Record<string, string> = {
          idle: t("terminal.agent.idle"),
          working: t("terminal.agent.working"),
          done: t("terminal.agent.done"),
          blocked: t("terminal.agent.blocked"),
          error: t("terminal.agent.error"),
          clear: "",
        };
        callbacks.current.onStatus(labels[shown] ?? "");
        if (shown === "blocked") callbacks.current.onNotice(t("terminal.agent.blocked"));
      }
      return true;
    });
    const status = terminal.parser.registerOscHandler(21337, (message) => {
      const field = message.split(";").find((part) => part.startsWith("status="));
      if (field !== undefined) callbacks.current.onStatus(field.slice(7, 107));
      return true;
    });
    const prompt = terminal.parser.registerOscHandler(133, (message) => {
      if (message === "A" || message.startsWith("A;")) {
        for (const [id, value] of programRecords) {
          if (value === "working" || value === "blocked") programRecords.delete(id);
        }
        programState = "";
        callbacks.current.onStatus("");
      }
      return false;
    });
    const selected = terminal.onSelectionChange(() => {
      if (copyOnSelect.current && terminal.hasSelection()) void navigator.clipboard?.writeText(terminal.getSelection());
    });
    return () => {
      clearTimeout(quiet);
      follower.dispose();
      refitRef.current = null;
      typed.dispose();
      titled.dispose();
      notice9.dispose();
      notice777.dispose();
      program.dispose();
      status.dispose();
      prompt.dispose();
      selected.dispose();
      socket.onclose = null;
      senderRef.current = null;
      socket.close();
      terminal.dispose();
    };
  }, [generation]);
  // Options apply to the running terminal; copy on select is read when text is selected.
  useEffect(() => {
    copyOnSelect.current = options.copyOnSelect;
    const terminal = terminalRef.current;
    if (!terminal) return;
    terminal.options.cursorStyle = options.cursorStyle;
    terminal.options.cursorBlink = options.cursorBlink;
    terminal.options.scrollback = options.scrollback;
  }, [options]);
  // The terminal wears the active theme and follows a switch of theme or mode while it runs.
  useEffect(
    () =>
      followTerminalTheme((theme) => {
        if (terminalRef.current) terminalRef.current.options.theme = theme;
      }),
    [],
  );
  // Full screen changes the container's size: measure again.
  useEffect(() => {
    void full;
    if (active) refitRef.current?.();
  }, [full, active]);
  // Selecting or restarting a terminal gives it focus. The socket and prompt can arrive after focus has moved.
  useEffect(() => {
    void generation;
    if (active) terminalRef.current?.focus();
  }, [active, generation]);
  useEffect(() => {
    if (!active || state !== "open") return;
    refitRef.current?.();
    if (!ready) return;
    connectTerminal((text) => senderRef.current?.(text), lineRef.current ?? undefined);
    return () => connectTerminal(null);
  }, [active, state, ready]);
  return (
    <div aria-hidden={!active || undefined} className={cn("absolute inset-0 flex flex-col", !active && "hidden")}>
      {state === "closed" && (
        <div className="flex shrink-0 items-center gap-2 px-4 py-1 text-xs text-muted-foreground">
          <span className="truncate">{reason || t("terminal.ended")}</span>
          <Button
            variant="ghost"
            size="sm"
            className="h-6"
            onClick={() => {
              setState("connecting");
              setReason("");
              setGeneration((n) => n + 1);
            }}
          >
            <RotateCcw aria-hidden />
            {t("terminal.restart")}
          </Button>
        </div>
      )}
      <div ref={host} className="min-h-0 flex-1 px-3 pb-1" />
      {touch && (
        <fieldset
          aria-label="Terminal keys"
          className="m-0 flex min-w-0 shrink-0 gap-1 overflow-x-auto border-0 px-3 py-1"
        >
          {(
            [
              ["Esc", "\x1b", "Escape"],
              ["Tab", "\t", "Tab"],
              ["Ctrl+C", "\x03", "Control+C"],
              ["Ctrl+Z", "\x1a", "Control+Z"],
              ["Ctrl+D", "\x04", "Control+D"],
              ["←", "D", "Arrow left"],
              ["↓", "B", "Arrow down"],
              ["↑", "A", "Arrow up"],
              ["→", "C", "Arrow right"],
            ] as const
          ).map(([label, key, accessibleName]) => (
            <Button
              key={label}
              variant="outline"
              size="sm"
              className="min-h-11 min-w-11 shrink-0"
              disabled={state !== "open"}
              aria-label={accessibleName}
              onClick={() => {
                if (!active) return;
                const arrows = ["←", "↓", "↑", "→"];
                const sequence = arrows.includes(label)
                  ? `\x1b${terminalRef.current?.modes?.applicationCursorKeysMode ? "O" : "["}${key}`
                  : key;
                lineRef.current?.typed(sequence);
                senderRef.current?.(sequence);
                terminalRef.current?.focus();
              }}
            >
              {label}
            </Button>
          ))}
        </fieldset>
      )}
    </div>
  );
}

const SCROLLBACK = [1_000, 10_000, 100_000];
const CURSORS: CursorStyle[] = ["block", "bar", "underline"];

/** Cursor style, blink, copy on select and scrollback, remembered in this browser. */
function OptionsMenu({
  options,
  onChange,
  onRename,
  onCloseTab,
}: {
  options: Options;
  onChange: (patch: Partial<Options>) => void;
  onRename: () => void;
  onCloseTab: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [sub, setSub] = useState<"cursor" | "scrollback" | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent) => {
      if (!ref.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);
  const row =
    "flex w-full items-center gap-3 rounded-lg px-2.5 py-1.5 text-left text-sm text-foreground/90 hover:bg-accent [&_svg]:size-4";
  const tick = <Check aria-hidden className="ml-auto text-switch" />;
  return (
    <div ref={ref} className="relative">
      <Button
        variant="ghost"
        size="icon"
        onClick={() => {
          setOpen((value) => !value);
          setSub(null);
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={t("terminal.options")}
        title={t("terminal.options")}
      >
        <Ellipsis aria-hidden />
      </Button>
      {open && (
        <AnchoredPopover anchor={ref} role="menu" className="w-60">
          <Button
            type="button"
            variant="ghost"
            role="menuitem"
            className={cn(row, "h-auto justify-start font-normal")}
            onClick={() => {
              setOpen(false);
              onRename();
            }}
          >
            {t("terminal.rename")}
            <kbd className="ml-auto font-sans text-xs text-muted-foreground">F2</kbd>
          </Button>
          <Button
            type="button"
            variant="ghost"
            role="menuitem"
            className={cn(row, "h-auto justify-start font-normal")}
            onClick={() => {
              setOpen(false);
              onCloseTab();
            }}
          >
            {t("terminal.closeTabItem")}
          </Button>
          <button
            type="button"
            role="menuitem"
            className={row}
            onClick={() => setSub(sub === "cursor" ? null : "cursor")}
          >
            {t("terminal.cursorStyle")}
            <span className="ml-auto text-muted-foreground capitalize">{options.cursorStyle}</span>
            <ChevronRight aria-hidden className="text-icon" />
          </button>
          {sub === "cursor" &&
            CURSORS.map((style) => (
              <button
                key={style}
                type="button"
                role="menuitemradio"
                aria-checked={options.cursorStyle === style}
                className={cn(row, "pl-6 capitalize")}
                onClick={() => onChange({ cursorStyle: style })}
              >
                {style}
                {options.cursorStyle === style && tick}
              </button>
            ))}
          <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={options.cursorBlink}
            className={row}
            onClick={() => onChange({ cursorBlink: !options.cursorBlink })}
          >
            {t("terminal.blink")}
            {options.cursorBlink && tick}
          </button>
          <button
            type="button"
            role="menuitemcheckbox"
            aria-checked={options.copyOnSelect}
            className={row}
            onClick={() => onChange({ copyOnSelect: !options.copyOnSelect })}
          >
            {t("terminal.copyOnSelect")}
            {options.copyOnSelect && tick}
          </button>
          <button
            type="button"
            role="menuitem"
            className={row}
            onClick={() => setSub(sub === "scrollback" ? null : "scrollback")}
          >
            {t("terminal.scrollback")}
            <span className="ml-auto text-muted-foreground">
              {t("terminal.lines", { lines: options.scrollback.toLocaleString() })}
            </span>
            <ChevronRight aria-hidden className="text-icon" />
          </button>
          {sub === "scrollback" &&
            SCROLLBACK.map((lines) => (
              <button
                key={lines}
                type="button"
                role="menuitemradio"
                aria-checked={options.scrollback === lines}
                className={cn(row, "pl-6")}
                onClick={() => onChange({ scrollback: lines })}
              >
                {t("terminal.lines", { lines: lines.toLocaleString() })}
                {options.scrollback === lines && tick}
              </button>
            ))}
        </AnchoredPopover>
      )}
    </div>
  );
}
