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
  clickSaveFree,
  GESTURE_MS,
  genuineClick,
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
  const useMockGesture = () => ({
    ...real.useGesture(),
    handlers: {
      onClickCapture: () => {
        gesture.pressed = gesture.genuine;
      },
      onKeyDownCapture: () => undefined,
    },
    take: () => {
      const pressed = gesture.pressed;
      gesture.pressed = false;
      return pressed;
    },
  });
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
      ({ nativeEvent: { isTrusted }, target, key }) as never;
    onClickCapture(event(false, button));
    onKeyDownCapture(event(true, area, " "));
    expect(result.current.take(true)).toBe(false);
    onClickCapture(event(true, button));
    expect(result.current.take(true)).toBe(true);
    expect(result.current.take(true)).toBe(false);
    onKeyDownCapture(event(true, pick, "Enter"));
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
 * each write waits until the test resolves it.
 */
function server(failures: string[] = [], held?: Array<() => void>) {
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
    expect((settled.error as Error).message).toBe("The disk is full");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
    expect(streams()).toHaveLength(2);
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
    expect((await waitFor(() => settled.error as Error)).message).toBe(CLICK_SAVE_BUSY);
    expect(await screen.findByRole("alert")).toHaveTextContent(`Not saved: ${CLICK_SAVE_BUSY}`);
    expect(streams()).toHaveLength(0);
    act(() => dismissOperation());
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
    expect(streams()).toHaveLength(1);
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
    expect((settled.error as Error).message).toBe(CLICK_SAVE_UNKNOWN);
    expect(clickSaveFree()).toBe(true);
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
