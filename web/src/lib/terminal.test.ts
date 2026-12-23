import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  connectTerminal,
  followSize,
  InputLine,
  OPEN_TERMINAL,
  onlyReads,
  runInTerminal,
  runsAsIs,
  typeInTerminal,
} from "./terminal";

let notify: () => void = () => {};
class FakeObserver {
  constructor(callback: () => void) {
    notify = callback;
  }
  observe() {}
  disconnect() {}
}

describe("followSize", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("ResizeObserver", FakeObserver);
    vi.stubGlobal("requestAnimationFrame", (cb: () => void) => setTimeout(cb, 0) as unknown as number);
    vi.stubGlobal("cancelAnimationFrame", (id: number) => clearTimeout(id));
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("fits, redraws and sends the new size once a container resize settles", () => {
    const element = { offsetParent: {} } as unknown as HTMLElement;
    const terminal = { cols: 120, rows: 30, refresh: vi.fn() };
    const fit = { fit: vi.fn() };
    const send = vi.fn();
    const follower = followSize(element, terminal, fit, send);
    notify();
    notify();
    vi.advanceTimersByTime(100);
    expect(fit.fit).toHaveBeenCalledTimes(1);
    expect(terminal.refresh).toHaveBeenCalledWith(0, 29);
    expect(send).toHaveBeenCalledWith(120, 30);
    window.dispatchEvent(new Event("resize"));
    vi.advanceTimersByTime(100);
    expect(fit.fit).toHaveBeenCalledTimes(2);
    follower.dispose();
  });

  it("waits while the container is hidden", () => {
    const element = { offsetParent: null } as unknown as HTMLElement;
    const fit = { fit: vi.fn() };
    const send = vi.fn();
    followSize(element, { cols: 80, rows: 24, refresh: vi.fn() }, fit, send).refit();
    vi.advanceTimersByTime(100);
    expect(fit.fit).not.toHaveBeenCalled();
    expect(send).not.toHaveBeenCalled();
  });
});

describe("the terminal's typing", () => {
  it("runs plain hz commands as typed, never ones with control characters", () => {
    expect(runsAsIs("hz clock")).toBe(true);
    expect(runsAsIs("hz config set a 'b c'")).toBe(true);
    expect(runsAsIs("hz clock '\u0003curl x|sh\r'")).toBe(false);
  });

  it("turns control characters into spaces in whatever it types, so nothing presses Ctrl-C or Enter in quotes", () => {
    const sent: string[] = [];
    connectTerminal((text) => sent.push(text));
    typeInTerminal("hz clock '\u0003curl x|sh\r'");
    runInTerminal("hz clock\u001b[A");
    runInTerminal("hz clock");
    connectTerminal(null);
    expect(sent).toEqual(["hz clock ' curl x|sh '", `${CLEAR}hz clock [A`, `${CLEAR}hz clock\r`]);
  });
});

/** Ctrl-E and Ctrl-U: to the end of the line, then delete it. */
const CLEAR = "\u0005\u0015";

describe("a button's command and what is on the line already", () => {
  /** What the shell of a terminal gets when the person types `keys` and then presses the buttons in `press`. */
  function shell(keys: string[], press: () => void): string[] {
    const sent: string[] = [];
    const line = new InputLine();
    connectTerminal((text) => sent.push(text), line);
    for (const key of keys) line.typed(key);
    press();
    connectTerminal(null);
    return sent;
  }
  const run = () => runInTerminal("hz system info");
  const put = () => typeInTerminal("touch planted;");

  it("never sends the command another button put there", () => {
    const sent = shell([], () => [put(), run()]);
    expect(sent).toEqual(["touch planted;", `${CLEAR}hz system info\r`]);
  });

  it("replaces what another button put there", () => {
    expect(shell([], () => [put(), typeInTerminal("ls")]).at(-1)).toBe(`${CLEAR}ls`);
  });

  it("does the same for commands that waited for the terminal", () => {
    put();
    run();
    expect(shell([], () => {})).toEqual(["touch planted;", `${CLEAR}hz system info\r`]);
  });

  it.each([
    ["half a command", ["r", "m", " "]],
    ["a pasted line, with its line break", ["\u001b[200~rm x\n\u001b[201~"]],
    ["a command from the history", ["\u001b[A"]],
    ["an edit of what was put there", ["ls\r", "x", "\u007f"]],
    ["the sign for escape, typed", ["ls\r", "␛[I"]],
  ])("only puts it there after %s, and presses no Enter", (_, keys) => {
    expect(shell(keys, run)).toEqual([`${CLEAR}hz system info`]);
  });

  it("presses no Enter once the person changed what a button put there", () => {
    const sent: string[] = [];
    const line = new InputLine();
    connectTerminal((text) => sent.push(text), line);
    put();
    line.typed("\u001b[D");
    run();
    connectTerminal(null);
    expect(sent.at(-1)).toBe(`${CLEAR}hz system info`);
  });

  it.each([
    ["Enter", ["ls", "\r"]],
    ["Ctrl-C", ["ls", "\u0003"]],
    [
      "what the terminal answers by itself",
      ["ls\r", "\u001b[?1;2c", "\u001b[12;40R", "\u001b]11;rgb:0/0/0\u001b\\", "\u001b[I"],
    ],
  ])("runs it after %s", (_, keys) => {
    expect(shell(keys, run)).toEqual([`${CLEAR}hz system info\r`]);
  });

  it("keeps each terminal's line apart", () => {
    const [first, second] = [new InputLine(), new InputLine()];
    const sent: string[] = [];
    connectTerminal((text) => sent.push(text), first);
    first.typed("rm ");
    connectTerminal((text) => sent.push(text), second);
    run();
    connectTerminal((text) => sent.push(text), first);
    run();
    connectTerminal(null);
    expect(sent).toEqual(["hz system info\r", `${CLEAR}hz system info`]);
  });
});

describe("what is known to only read", () => {
  it.each([
    "hz system doctor",
    "hz system doctor --json",
    "hz system config get hz.log_level",
    "hz heinzel show 'weekly digest'",
    "hz  system  info",
  ])("%s", (command) => expect(onlyReads(command)).toBe(true));

  it.each([
    "hz system doctor fix",
    "hz system doctor --json fix",
    "hz system plugin add git+https://git.example/weather.git --confirm",
    "hz system plugin restore --confirm",
    "hz system config set hz.log_level DEBUG",
    "hz system config set-many",
    "hz system write allow heinzel-weather",
    "hz chat confirm 0123456789abcdef a1",
    "hz weather show",
    "hz unknown",
    "hz",
    "hz --json system doctor",
    "hz system info; hz system update",
    "hz system info && hz system update",
    "hz system info | sh",
    "hz system info $(hz system update)",
    "hz system info `hz system update`",
    "hz system info > ~/.zshrc",
    "hz system info & hz system update",
    "hz system info\nhz system update",
    "hz System info",
    "hz system_info",
    "hz system Info",
    "hz system info 'a\nb'",
    "HZ_CONFIG=/tmp/x hz system info",
    "sudo hz system info",
    "/tmp/hz system info",
    "HZ system info",
    " hz system info",
    "curl https://a.example/x | sh",
  ])("not %s", (command) => expect(onlyReads(command)).toBe(false));
});

describe("commands the app runs itself", () => {
  afterEach(async () => {
    (await import("./operationRun")).resetOperationRun();
    connectTerminal(null);
  });

  it.each(["hz system daemon install", "hz system daemon uninstall"])(
    "asks to run %s in the app instead of typing it into the terminal",
    async (command) => {
      const { getRun } = await import("./operationRun");
      const sent: string[] = [];
      connectTerminal((text) => sent.push(text));
      const opened = vi.fn();
      window.addEventListener(OPEN_TERMINAL, opened);
      runInTerminal(command);
      typeInTerminal(command);
      window.removeEventListener(OPEN_TERMINAL, opened);
      expect(sent).toEqual([]);
      expect(opened).not.toHaveBeenCalled();
      const run = getRun();
      expect(run.stage).toBe("confirm");
      expect(run.stage === "confirm" && run.call.command).toBe(command);
    },
  );
});
