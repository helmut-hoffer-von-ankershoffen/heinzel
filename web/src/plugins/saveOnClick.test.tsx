import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { dismissOperation, getRun, requestOperation, resetOperationRun, startOperation } from "@/lib/operationRun";
import { expectAccessible } from "@/test/render";
import {
  CLICK_SAVE_BUSY,
  CLICK_SAVE_UNKNOWN,
  clearOf,
  clickSaveFree,
  GESTURE_MS,
  genuineClick,
  namedControl,
  pressedControl,
  SAVED_MS,
  SaveToast,
  type useGesture,
} from "./saveOnClick";
import { InstalledView, type ViewEntry, type ViewProps } from "./Views";

const gesture = vi.hoisted(() => ({ genuine: true, pressed: false }));
vi.mock("./saveOnClick", async (original) => {
  const real = await original<typeof import("./saveOnClick")>();
  // jsdom can't make a trusted event: in the view a click is one genuine press while `gesture.genuine`, used up by the
  // first write as the real `take` does. The real `useGesture`, `pressedControl` and `genuineClick` are tested below.
  const useMockGesture = () => {
    const own = real.useGesture();
    return {
      ...own,
      handlers: {
        onClickCapture: (event: { target: EventTarget }) => {
          gesture.pressed = gesture.genuine;
          own.control.current = event.target as Element;
        },
        onKeyDownCapture: () => undefined,
      },
      take: () => {
        const pressed = gesture.pressed;
        gesture.pressed = false;
        return pressed;
      },
    };
  };
  return { ...real, useGesture: useMockGesture, realUseGesture: real.useGesture };
});

const activation = (isActive?: boolean) =>
  vi.stubGlobal("navigator", { ...navigator, userActivation: isActive === undefined ? undefined : { isActive } });

describe("a genuine click", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    document.body.innerHTML = "";
  });
  it("is a trusted click or key press in a visible view, moments ago, while the page is activated", async () => {
    const { genuineClick: real } = await vi.importActual<typeof import("./saveOnClick")>("./saveOnClick");
    activation(true);
    expect(real(1000, true, 1000 + GESTURE_MS)).toBe(true);
    expect(real(1000, true, 1000 + GESTURE_MS + 1)).toBe(false);
    expect(real(null, true, 1000)).toBe(false);
    expect(real(2000, true, 1000)).toBe(false);
    expect(real(1000, false, 1001)).toBe(false);
    activation(false);
    expect(real(1000, true, 1001)).toBe(false);
    activation(undefined);
    expect(real(1000, true, 1001)).toBe(true);
    activation(true);
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    expect(real(1000, true, 1001)).toBe(false);
    vi.restoreAllMocks();
    expect(genuineClick).toBe(real);
  });

  it("counts a press of a control, never typing in a field or a click elsewhere", () => {
    document.body.innerHTML = `<button>Save</button><div role="button">Pick</div><input type="checkbox">
      <textarea></textarea><input type="text"><a href="#x">Link</a><p>Text</p><div contenteditable>Note</div>`;
    const [button, pick, box, area, field, link, text, editable] = document.body.querySelectorAll("*");
    for (const control of [button, pick, box]) expect(pressedControl(control ?? null)).toBe(true);
    for (const other of [area, field, link, text, editable]) expect(pressedControl(other ?? null)).toBe(false);
    // A key on a native control is no press of its own: the browser clicks it, and that click is the one press.
    for (const native of [button, box])
      for (const key of ["Enter", " "]) expect(pressedControl(native ?? null, key)).toBe(false);
    expect(pressedControl(pick ?? null, "Enter")).toBe(true);
    expect(pressedControl(pick ?? null, " ")).toBe(true);
    expect(pressedControl(pick ?? null, "a")).toBe(false);
    for (const typing of [area, field, editable]) expect(pressedControl(typing ?? null, " ")).toBe(false);
  });

  describe("a key that a button names for itself", () => {
    const key = (name: string, more: Partial<KeyboardEvent> = {}) =>
      Object.assign(new KeyboardEvent("keydown", { key: name }), more);
    const held = (name: string, init: KeyboardEventInit) => new KeyboardEvent("keydown", { key: name, ...init });
    const page = (html: string) => {
      document.body.innerHTML = `<main><p tabindex="-1">Card</p>${html}</main>`;
      const view = document.querySelector("main") as Element;
      return { view, card: view.querySelector("p"), button: view.querySelector("[aria-keyshortcuts]") };
    };

    it("is a press of that button, wherever in the view the focus is", () => {
      const { view, card, button } = page('<button aria-keyshortcuts="A">Approve</button>');
      expect(namedControl(view, card, key("a"))).toBe(button);
      expect(namedControl(view, card, key("A"))).toBe(button); // caps lock
      expect(namedControl(view, card, key("b"))).toBeNull();
    });

    it("needs exactly the keys that are named", () => {
      const { view, card, button } = page('<button aria-keyshortcuts="Shift+R Control+Alt+R ?">Reject</button>');
      expect(namedControl(view, card, held("R", { shiftKey: true }))).toBe(button);
      expect(namedControl(view, card, held("r", { ctrlKey: true, altKey: true }))).toBe(button);
      expect(namedControl(view, card, held("?", { shiftKey: true }))).toBe(button);
      for (const init of [{}, { metaKey: true }, { ctrlKey: true }, { shiftKey: true, metaKey: true }])
        expect(namedControl(view, card, held("r", init))).toBeNull();
    });

    it("is nothing while typing, for a key held down or for Enter and Space", () => {
      const { view, card } = page(
        '<button aria-keyshortcuts="A Enter">Yes</button><textarea></textarea><input><div contenteditable>x</div>',
      );
      for (const field of view.querySelectorAll("textarea, input, [contenteditable]"))
        expect(namedControl(view, field, key("a"))).toBeNull();
      expect(namedControl(view, card, held("a", { repeat: true }))).toBeNull();
      expect(namedControl(view, card, held("a", { isComposing: true }))).toBeNull();
      expect(namedControl(view, card, key("Enter"))).toBeNull();
    });

    it.each([
      ["switched off", '<button disabled aria-keyshortcuts="A">Yes</button>'],
      ["said to be off", '<button aria-disabled="true" aria-keyshortcuts="A">Yes</button>'],
      ["not on show", '<div hidden><button aria-keyshortcuts="A">Yes</button></div>'],
      ["behind something", '<div inert><button aria-keyshortcuts="A">Yes</button></div>'],
      ["named twice", '<button aria-keyshortcuts="A">Yes</button><button aria-keyshortcuts="a">All</button>'],
      ["no button", '<a href="#x" aria-keyshortcuts="A">Go</a>'],
    ])("is nothing for a control that is %s", (_, html) => {
      const { view, card } = page(html);
      expect(namedControl(view, card, key("a"))).toBeNull();
    });

    it("counts for one write, and a key that names nothing counts for none", async () => {
      const { realUseGesture } = (await import("./saveOnClick")) as unknown as { realUseGesture: typeof useGesture };
      activation(true);
      const { result } = renderHook(() => realUseGesture());
      const { view, card, button } = page('<button aria-keyshortcuts="A">Approve</button>');
      const down = (name: string, isTrusted = true) =>
        result.current.handlers.onKeyDownCapture({
          nativeEvent: { key: name, isTrusted, altKey: false, ctrlKey: false, metaKey: false, shiftKey: false },
          currentTarget: view,
          target: card,
          key: name,
        } as never);
      down("x");
      expect(result.current.take(true)).toBe(false);
      down("a", false);
      expect(result.current.take(true)).toBe(false);
      down("a");
      expect(result.current.control.current).toBe(button);
      expect(result.current.take(true)).toBe(true);
      expect(result.current.take(true)).toBe(false);
    });
  });

  it("counts only trusted presses, and one press is one write", async () => {
    const { realUseGesture } = (await import("./saveOnClick")) as unknown as {
      realUseGesture: typeof useGesture;
    };
    activation(true);
    const { result } = renderHook(() => realUseGesture());
    const { onClickCapture, onKeyDownCapture } = result.current.handlers;
    document.body.innerHTML = '<button>Save</button><textarea></textarea><div role="button">Pick</div>';
    const [button, area, pick] = document.body.querySelectorAll("*");
    const event = (isTrusted: boolean, target: Element | null | undefined, key?: string) =>
      ({ nativeEvent: { isTrusted, key }, currentTarget: document.body, target, key }) as never;
    onClickCapture(event(false, button));
    onKeyDownCapture(event(true, area, " "));
    expect(result.current.take(true)).toBe(false);
    onClickCapture(event(true, button));
    expect(result.current.control.current).toBe(button);
    expect(result.current.take(true)).toBe(true);
    expect(result.current.take(true)).toBe(false);
    onKeyDownCapture(event(true, pick, "Enter"));
    expect(result.current.control.current).toBe(pick);
    expect(result.current.take(false)).toBe(false);
    expect(result.current.take(true)).toBe(false);
    // Space on a button: its key down is no press, the browser's click after it is the one press.
    onKeyDownCapture(event(true, button, " "));
    expect(result.current.take(true)).toBe(false);
    onKeyDownCapture(event(true, button, " "));
    onClickCapture(event(true, button));
    expect(result.current.take(true)).toBe(true);
    expect(result.current.take(true)).toBe(false);
  });
});

describe("the save toast", () => {
  it("says saving, saved (then goes) and not saved with the reason and Retry, without a dialog", async () => {
    vi.useFakeTimers();
    const close = vi.fn();
    const { rerender, container } = render(<SaveToast saving={{ stage: "saving", label: "Save" }} onClose={close} />);
    expect(screen.getByRole("status")).toHaveTextContent("Save: Saving…");
    expect(screen.queryByRole("dialog")).toBeNull();
    rerender(<SaveToast saving={{ stage: "saved", label: "Save" }} onClose={close} />);
    expect(screen.getByRole("status")).toHaveTextContent("Save: Saved");
    act(() => void vi.advanceTimersByTime(SAVED_MS));
    expect(close).toHaveBeenCalledOnce();
    vi.useRealTimers();
    const retry = vi.fn();
    rerender(<SaveToast saving={{ stage: "failed", label: "Save", error: "Offline", retry }} onClose={close} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Not saved: Offline");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
    await expectAccessible(container.ownerDocument.body);
  });

  it("takes no press until it offers a Retry: what lies under it works at once", () => {
    const toast = () => document.querySelector("[data-save-toast]");
    const { rerender } = render(<SaveToast saving={{ stage: "saving", label: "Save" }} onClose={vi.fn()} />);
    expect(toast()).toHaveClass("pointer-events-none");
    rerender(<SaveToast saving={{ stage: "saved", label: "Save" }} onClose={vi.fn()} />);
    expect(toast()).toHaveClass("pointer-events-none");
    rerender(<SaveToast saving={{ stage: "failed", label: "Save", error: "x", retry: vi.fn() }} onClose={vi.fn()} />);
    expect(toast()).not.toHaveClass("pointer-events-none");
  });

  it("says the action's own words, and hz's where it names none", () => {
    const words = { saving: "Asking", saved: "Asked", notSaved: "Not asked" };
    const { rerender } = render(<SaveToast saving={{ stage: "saving", label: "Ask", words }} onClose={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("Ask: Asking…");
    rerender(<SaveToast saving={{ stage: "saved", label: "Ask", words }} onClose={vi.fn()} />);
    expect(screen.getByRole("status")).toHaveTextContent("Ask: Asked");
    const failed = { stage: "failed", label: "Ask", error: "Offline", retry: vi.fn() } as const;
    rerender(<SaveToast saving={{ ...failed, words }} onClose={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Ask: Not asked: Offline");
    rerender(<SaveToast saving={{ ...failed, words: { saved: "Asked" } }} onClose={vi.fn()} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Ask: Not saved: Offline");
  });

  it("stands above or below the control that was pressed when it would cover it", () => {
    const toast = { left: 130, right: 260, top: 728, bottom: 768 }; // its own place at 390 x 844
    const wide = (top: number) => ({ left: 16, right: 374, top, bottom: top + 44 });
    expect(clearOf(toast, wide(100), 48, 796)).toBeNull();
    expect(clearOf(toast, { left: 300, right: 374, top: 730, bottom: 774 }, 48, 796)).toBeNull();
    expect(clearOf(toast, wide(740), 48, 796)).toBe(740 - 8 - 40);
    // Touching counts: the finger that pressed is there too.
    expect(clearOf(toast, wide(680), 48, 796)).toBe(680 - 8 - 40);
    // A low window: no room above it under the app's bar, but some below.
    expect(clearOf({ ...toast, top: 60, bottom: 100 }, wide(60), 48, 300)).toBe(60 + 44 + 8);
    // None either way: it stays, and lets the press through.
    expect(clearOf({ ...toast, top: 60, bottom: 100 }, wide(60), 48, 140)).toBeNull();
  });

  it("moves up when it grows after it was placed, as a failure's buttons make it", () => {
    let height = 36;
    // The buttons in the toast watch their own size too: only what watches the toast itself is told.
    const watching: Array<{ element: Element; told: () => void }> = [];
    vi.stubGlobal(
      "ResizeObserver",
      class {
        constructor(private readonly told: () => void) {}
        observe(element: Element) {
          watching.push({ element, told: this.told });
        }
        disconnect() {}
      },
    );
    const button = document.body.appendChild(document.createElement("button"));
    button.getBoundingClientRect = () => new DOMRect(16, 740, 358, 44);
    vi.spyOn(HTMLDivElement.prototype, "getBoundingClientRect").mockImplementation(
      () => new DOMRect(60, 768 - height, 270, height),
    );
    const failed = { stage: "failed", label: "Ask", error: "Offline", retry: vi.fn(), by: button } as const;
    render(<SaveToast saving={failed} onClose={vi.fn()} />);
    const toast = document.querySelector<HTMLElement>("[data-save-toast]");
    expect(toast?.style.top).toBe(`${740 - 8 - 36}px`);
    height = 58;
    act(() => {
      for (const { element, told } of watching) if (element === toast) told();
    });
    expect(toast?.style.top).toBe(`${740 - 8 - 58}px`);
    button.remove();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("measures the pressed control on the page, and goes back once it is gone", () => {
    const button = document.body.appendChild(document.createElement("button"));
    button.getBoundingClientRect = () => new DOMRect(16, 740, 358, 44);
    // Its own place is what the stylesheet says; anything set on the element itself moves it.
    vi.spyOn(HTMLDivElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return new DOMRect(130, this.style.top || this.style.bottom ? 0 : 728, 130, 40);
    });
    const { rerender } = render(
      <SaveToast saving={{ stage: "saving", label: "Save", by: button }} onClose={vi.fn()} />,
    );
    const toast = document.querySelector<HTMLElement>("[data-save-toast]");
    expect(toast?.style.top).toBe(`${740 - 8 - 40}px`);
    // Still clear of it at the next stage, measured from its own place and not from where it was moved to.
    rerender(<SaveToast saving={{ stage: "saved", label: "Save", by: button }} onClose={vi.fn()} />);
    expect(toast?.style.top).toBe(`${740 - 8 - 40}px`);
    button.remove();
    act(() => void window.dispatchEvent(new Event("resize")));
    expect(toast?.style.top).toBe("");
    vi.restoreAllMocks();
  });
});

const call = {
  method: "POST" as const,
  path: "/example/save-note",
  query: {},
  body: {},
  command: "hz example save-note",
  summary: "Save a note.",
  read_only: false,
  show_command: true,
  consent: "click" as const,
  consent_operation: "example:save-note",
  consent_plugin: "heinzel-example",
};

function entryWith(consent: "click" | "offer" | null, qualifies = true): ViewEntry {
  const declared = qualifies ? { consent } : { consent: null, consent_operation: null, consent_plugin: null };
  return {
    id: "example:desk",
    title: "Desk",
    fallback: "Use the CLI.",
    slot: "panel",
    order: 0,
    refresh: 60,
    abi: 1,
    section: null,
    route: null,
    bundle: `/plugin-assets/example/${consent ?? "none"}/index.js`,
    styles: [],
    actions: {
      save: {
        kind: "operation",
        operation: "save-note",
        inputs: ["note"],
        show_command: true,
        call: { ...call, ...declared },
      },
    },
    source: null,
    problem: null,
  } as ViewEntry;
}

const settled: { result?: unknown; error?: unknown } = {};
const Twice = ({ submit }: ViewProps) => (
  <button
    type="button"
    onClick={() => {
      void submit("save", { note: "one" }).catch(() => undefined);
      void submit("save", { note: "two" }).then(
        (result) => (settled.result = result),
        (error) => (settled.error = error),
      );
    }}
  >
    Save twice
  </button>
);
const Toggle = ({ run }: ViewProps) => (
  <button type="button" onClick={() => run("save", { summary: "Keep the box ticked." })}>
    Tick
  </button>
);
/** Two saves on one page: the second takes the toast over from the first. */
const Pair = (props: ViewProps) => (
  <>
    <Desk {...props} />
    <button type="button" onClick={() => void props.submit("save", { note: "other" })}>
      Save other
    </button>
  </>
);
const Desk = ({ submit }: ViewProps) => (
  <button
    type="button"
    onClick={() =>
      void submit("save", { note: "hi" }).then(
        (result) => (settled.result = result),
        (error) => (settled.error = error),
      )
    }
  >
    Save note
  </button>
);

/**
 * The web head: each write streams its result, or fails with `failures` first; every request is kept. With `held`,
 * each write waits until the test resolves it. `keep` answers when the choice "from now on" is stored.
 */
function server(failures: string[] = [], held?: Array<() => void>, keep?: () => Promise<Response>) {
  const requests: Request[] = [];
  const fetched = vi.fn(async (input: Request) => {
    requests.push(input.clone());
    if (input.url.includes("/api/stream/")) {
      if (held) await new Promise<void>((resolve) => held.push(resolve));
      const failure = failures.shift();
      if (failure) return Response.json({ error: failure }, { status: 400 });
      return new Response(`event: result\ndata: ${JSON.stringify({ data: "saved" })}\n\n`, {
        headers: { "Content-Type": "text/event-stream" },
      });
    }
    if (keep && input.url.includes("save-on-click")) return keep();
    return Response.json([]);
  });
  vi.stubGlobal("fetch", fetched);
  const streams = () => requests.filter((request) => request.url.includes("/api/stream/"));
  return { requests, streams };
}

function mount(entry: ViewEntry, component: (props: ViewProps) => React.ReactNode = Desk, also?: ViewEntry) {
  const client = queryClient();
  client.setQueryData(["view-factory", entry.id, entry.bundle], () => component);
  if (also) client.setQueryData(["view-factory", also.id, also.bundle], () => component);
  return render(
    <Providers client={client}>
      <MemoryRouter>
        <InstalledView entry={entry} onClose={() => undefined} />
        {also && <InstalledView entry={also} onClose={() => undefined} />}
      </MemoryRouter>
    </Providers>,
  );
}

describe("a view's write that saves on click", () => {
  beforeEach(() => {
    gesture.genuine = true;
    gesture.pressed = false;
    delete settled.result;
    delete settled.error;
  });
  afterEach(() => {
    resetOperationRun();
    vi.unstubAllGlobals();
  });

  it("saves on the person's click through the same stream endpoint, with a toast and no dialog", async () => {
    const { streams } = server();
    mount(entryWith("click"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    await waitFor(() => expect(settled.result).toBe("saved"));
    // The endpoint the dialog's Run uses, so the head records the write as it records a confirmed one.
    const [request] = streams();
    expect(new URL(request?.url ?? "").pathname).toBe("/api/stream/example/save-note");
    expect(request?.method).toBe("POST");
    expect(await request?.json()).toEqual({ note: "hi" });
    expect(getRun().stage).toBe("idle");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(await screen.findByRole("status")).toHaveTextContent("Save a note.: Saved");
  });

  it("says why it failed and saves again on Retry", async () => {
    const { streams } = server(["The disk is full"]);
    mount(entryWith("click"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: The disk is full");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
    expect(streams()).toHaveLength(2);
    expect(settled).toEqual({ result: "saved" });
  });

  it("tells the page how the Retry ended, instead of a failure it could not take back", async () => {
    const { streams } = server(["The disk is full", "Still full"]);
    mount(entryWith("click"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: The disk is full");
    // Open while a Retry is on offer, also through a second failure.
    expect(settled).toEqual({});
    await userEvent.dblClick(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Not saved: Still full"));
    expect(settled).toEqual({});
    expect(streams()).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(settled).toEqual({ result: "saved" }));
    expect(streams()).toHaveLength(3);
  });

  it.each(["the toast is closed", "the view goes", "another save takes its place"])(
    "fails for the page once nothing offers a Retry any more: %s",
    async (how) => {
      server(["The disk is full"]);
      const view = mount(entryWith("click"), how === "another save takes its place" ? Pair : Desk);
      await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
      await screen.findByRole("alert");
      expect(settled).toEqual({});
      if (how === "the toast is closed") await userEvent.click(screen.getByRole("button", { name: "Close" }));
      else if (how === "the view goes") view.unmount();
      else await userEvent.click(screen.getByRole("button", { name: "Save other" }));
      await waitFor(() => expect((settled.error as Error | undefined)?.message).toBe("The disk is full"));
      expect(settled.result).toBeUndefined();
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    },
  );

  it("says the declared words with what was typed, one short line, and stands clear of the button", async () => {
    server();
    const entry = entryWith("click");
    const effect = entry.actions?.save as { call: Record<string, unknown> };
    effect.call = { ...effect.call, saving: "Asking", saved: "Asked: {note} and more than fits in", not_saved: null };
    mount(entry);
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    const said = await screen.findByText(/Asked: hi/);
    expect(said).toHaveTextContent("Asked: hi and more than fits in");
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
  });

  it("asks in the dialog when no genuine click asked for it", async () => {
    gesture.genuine = false;
    const { streams } = server();
    mount(entryWith("click"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("dialog", { name: "Save a note." })).toHaveTextContent("Show the exact command");
    expect(streams()).toHaveLength(0);
    act(() => dismissOperation());
    await waitFor(() => expect((settled.error as Error).message).toBe("Cancelled"));
  });

  it("asks in the dialog when the server didn't say it may save on click", async () => {
    const { streams } = server();
    mount(entryWith(null));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("dialog", { name: "Save a note." })).toBeInTheDocument();
    expect(streams()).toHaveLength(0);
    act(() => dismissOperation());
  });

  it("asks once and, kept checked, allows that action to save on click from then on", async () => {
    const { requests, streams } = server();
    mount(entryWith("offer"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("checkbox", { name: "Save on click from now on" })).toBeChecked();
    await act(() => startOperation(() => undefined));
    await waitFor(() => expect(settled.result).toBe("saved"));
    expect(new URL(streams()[0]?.url ?? "").pathname).toBe("/api/stream/example/save-note");
    await waitFor(() => expect(requests.some((r) => r.url.includes("save-on-click"))).toBe(true));
    const request = requests.find((r) => r.url.includes("save-on-click"));
    expect(request?.method).toBe("POST");
    expect(await request?.json()).toEqual({
      plugin: "heinzel-example",
      state: "on",
      operation: "example:save-note",
    });
  });

  it("keeps to that choice at once, and asks again if it could not be stored", async () => {
    let answer: (response: Response) => void = () => undefined;
    const { streams } = server([], undefined, () => new Promise((resolve) => (answer = resolve)));
    mount(entryWith("offer"));
    const press = async () => userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    await press();
    await screen.findByRole("checkbox", { name: "Save on click from now on" });
    await act(() => startOperation(() => undefined));
    act(() => dismissOperation());
    await press(); // the choice is still on its way
    await waitFor(() => expect(streams()).toHaveLength(2));
    expect(screen.queryByRole("dialog")).toBeNull();
    await act(async () => answer(Response.json({ error: "read-only" }, { status: 400 })));
    await waitFor(() => expect(clickSaveFree()).toBe(true));
    await press();
    expect(await screen.findByRole("dialog", { name: "Save a note." })).toBeInTheDocument();
    expect(streams()).toHaveLength(2);
    act(() => dismissOperation());
  });

  it("saves one write per click: a second write of the same click asks in the dialog", async () => {
    const { streams } = server();
    mount(entryWith("click"), Twice);
    await userEvent.click(await screen.findByRole("button", { name: "Save twice" }));
    expect(await screen.findByRole("dialog", { name: "Save a note." })).toBeInTheDocument();
    await waitFor(() => expect(streams()).toHaveLength(1));
    expect(await streams()[0]?.json()).toEqual({ note: "one" });
    act(() => dismissOperation());
    await waitFor(() => expect((settled.error as Error).message).toBe("Cancelled"));
    expect(streams()).toHaveLength(1);
  });

  it("saves one at a time across views: a second view's click save goes to the dialog", async () => {
    const held: Array<() => void> = [];
    const { streams } = server([], held);
    const other = {
      ...entryWith("click"),
      id: "example:shelf",
      title: "Shelf",
      bundle: "/plugin-assets/example/2/index.js",
    };
    mount(entryWith("click"), Desk, other);
    const [first, second] = await screen.findAllByRole("button", { name: "Save note" });
    await userEvent.click(first as HTMLElement);
    await waitFor(() => expect(held).toHaveLength(1));
    await userEvent.click(second as HTMLElement);
    expect(await screen.findByRole("dialog", { name: "Save a note." })).toBeInTheDocument();
    act(() => dismissOperation());
    await waitFor(() => expect((settled.error as Error).message).toBe("Cancelled"));
    act(() => held.shift()?.());
    await waitFor(() => expect(settled.result).toBe("saved"));
    expect(streams()).toHaveLength(1);
  });

  it("holds a click save while the dialog asks about a write, says so and saves on Retry after", async () => {
    const { streams } = server();
    mount(entryWith("click"));
    requestOperation({ ...call, consent: null });
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`Not saved: ${CLICK_SAVE_BUSY}`);
    expect(streams()).toHaveLength(0);
    expect(settled).toEqual({});
    act(() => dismissOperation());
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
    expect(streams()).toHaveLength(1);
    expect(settled).toEqual({ result: "saved" });
  });

  it("says so when a run-style click action is held, instead of dropping the press", async () => {
    const { streams } = server();
    mount(entryWith("click"), Toggle);
    requestOperation({ ...call, consent: null });
    await userEvent.click(await screen.findByRole("button", { name: "Tick" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`Not saved: ${CLICK_SAVE_BUSY}`);
    expect(streams()).toHaveLength(0);
    act(() => dismissOperation());
  });

  it("gives the turn back when a click save gets no answer in time, and says the outcome is unknown", async () => {
    const { streams } = server([], []);
    vi.spyOn(AbortSignal, "timeout").mockImplementation(() =>
      AbortSignal.abort(new DOMException("No answer.", "TimeoutError")),
    );
    mount(entryWith("click"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`Not saved: ${CLICK_SAVE_UNKNOWN}`);
    expect(clickSaveFree()).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await waitFor(() => expect((settled.error as Error).message).toBe(CLICK_SAVE_UNKNOWN));
    expect(streams()).toHaveLength(0);
    vi.restoreAllMocks();
  });

  it("runs no Retry while another view's click save runs, and says why", async () => {
    const held: Array<() => void> = [];
    const { streams } = server(["The disk is full"], held);
    const other = {
      ...entryWith("click"),
      id: "example:shelf",
      title: "Shelf",
      bundle: "/plugin-assets/example/2/index.js",
    };
    mount(entryWith("click"), Desk, other);
    const [first, second] = await screen.findAllByRole("button", { name: "Save note" });
    await userEvent.click(first as HTMLElement);
    await waitFor(() => expect(held).toHaveLength(1));
    act(() => held.shift()?.());
    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: The disk is full");
    await userEvent.click(second as HTMLElement);
    await waitFor(() => expect(held).toHaveLength(1));
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(`Not saved: ${CLICK_SAVE_BUSY}`);
    expect(streams()).toHaveLength(2);
    act(() => held.shift()?.());
    await waitFor(() => expect(settled.result).toBe("saved"));
    expect(streams()).toHaveLength(2);
  });

  it("shows the exact command as always for a write that may never save on click", async () => {
    const { streams } = server();
    mount(entryWith(null, false));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).not.toHaveTextContent("Show the exact command");
    expect(dialog).toHaveTextContent("hz example save-note");
    expect(screen.queryByRole("checkbox", { name: "Save on click from now on" })).toBeNull();
    expect(streams()).toHaveLength(0);
    act(() => dismissOperation());
  });

  it("allows nothing when the box is unchecked or the question is cancelled", async () => {
    const { requests } = server();
    mount(entryWith("offer"));
    await userEvent.click(await screen.findByRole("button", { name: "Save note" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Save on click from now on" }));
    await act(() => startOperation(() => undefined));
    await waitFor(() => expect(settled.result).toBe("saved"));
    delete settled.result;
    await userEvent.click(screen.getByRole("button", { name: "Save note" }));
    await screen.findByRole("checkbox", { name: "Save on click from now on" });
    act(() => dismissOperation());
    await waitFor(() => expect((settled.error as Error).message).toBe("Cancelled"));
    expect(requests.some((r) => r.url.includes("save-on-click"))).toBe(false);
  });
});
