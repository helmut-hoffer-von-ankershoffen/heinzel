import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ListChecks, RefreshCw } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FooterItem } from "./FooterItem";
import { FOOTER_MORE, FOOTER_RELOCATED, FooterLayout, FooterMore, FooterPart, FooterWord } from "./FooterLayout";
import { PaneAction } from "./PaneActions";

function Counter({ mounted }: { mounted: () => void }) {
  const [count, setCount] = useState(0);
  useEffect(() => {
    mounted();
  }, [mounted]);
  return (
    <button type="button" data-state="ok" onClick={() => setCount((value) => value + 1)}>
      Daemon {count}
    </button>
  );
}

function Empty() {
  return null;
}

function Asked() {
  const [request, setRequest] = useState(0);
  useEffect(() => {
    const ask = () => setRequest((count) => count + 1);
    window.addEventListener("test:ask", ask);
    return () => window.removeEventListener("test:ask", ask);
  }, []);
  return (
    <FooterItem
      label="Updates"
      state="warn"
      text="Updates"
      openRequest={request}
      actions={<PaneAction icon={RefreshCw}>Check for updates</PaneAction>}
    >
      <p>Up to date.</p>
    </FooterItem>
  );
}

function measuredFooter(initialWidth: number, daemon?: ReactNode, update?: ReactNode) {
  let width = initialWidth;
  const sizes: Record<string, number> = {
    version: 48,
    daemon: 24,
    update: 24,
    health: 24,
    clock: 80,
    [FOOTER_MORE]: 24,
  };
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    let value =
      this.tagName === "FOOTER"
        ? width
        : (sizes[this.getAttribute("data-footer-content") ?? this.getAttribute("data-footer-part") ?? ""] ?? 0);
    if (this.hasAttribute("data-footer-content") && !this.childElementCount) value = 0;
    const word = this.matches("[data-footer-word]") ? this : this.querySelector("[data-footer-word]");
    if (word === this) value = 100;
    else if (word && this.hasAttribute("data-footer-content") && word.parentElement?.style.width !== "0px")
      value += 100;
    return new DOMRect(0, 0, value, 24);
  });
  const drivers = new Set<() => void>();
  const observed = new Set<Element>();
  class Observer implements ResizeObserver {
    private fire: () => void;
    constructor(callback: ResizeObserverCallback) {
      this.fire = () => callback([], this);
      drivers.add(this.fire);
    }
    observe(element: Element) {
      observed.add(element);
    }
    unobserve(element: Element) {
      observed.delete(element);
    }
    disconnect() {
      drivers.delete(this.fire);
    }
  }
  vi.stubGlobal("ResizeObserver", Observer);
  const view = render(
    <FooterLayout style={{ columnGap: 8, padding: 0, borderWidth: 0 }}>
      <FooterPart id="version" pinned>
        <button type="button">Version</button>
      </FooterPart>
      <FooterPart id="daemon" priority={30}>
        {daemon ?? (
          <button type="button" data-state="ok">
            Daemon
          </button>
        )}
      </FooterPart>
      <FooterPart id="update" priority={100}>
        {update ?? <button type="button">Update</button>}
      </FooterPart>
      <FooterPart id="health" priority={90}>
        <button type="button">Health</button>
      </FooterPart>
      <FooterPart id="clock" pinned>
        <button type="button">Clock</button>
      </FooterPart>
      <FooterMore />
    </FooterLayout>,
  );
  return {
    ...view,
    observed,
    relocate: (next: number) => {
      width = next;
      act(() => window.dispatchEvent(new Event(FOOTER_RELOCATED)));
    },
    resize: async (next: number) => {
      width = next;
      await act(() => {
        for (const driver of drivers) driver();
      });
    },
  };
}

/** A narrow footer whose resources pane is pinned from the open More list. */
async function pinnedInMore() {
  const user = userEvent.setup();
  const { resize } = measuredFooter(
    220,
    <FooterItem label="Computer resources" state="ok" text="CPU">
      <p>Resource details</p>
    </FooterItem>,
  );
  await user.click(await screen.findByRole("button", { name: "More status items" }));
  const popup = await screen.findByRole("region", { name: "More status items" });
  await waitFor(() => expect(popup).toHaveFocus());
  const trigger = within(popup).getByRole("button", { name: "Computer resources" });
  await user.click(trigger);
  expect(trigger).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByRole("region", { name: "Computer resources" })).toHaveFocus();
  return { user, resize, popup, trigger };
}
afterEach(() => vi.restoreAllMocks());

describe("measured footer controls", () => {
  it("keeps newly mounted controls inert until their first capacity measurement commits", () => {
    const frames: FrameRequestCallback[] = [];
    vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => frames.push(callback));
    const { container } = measuredFooter(220);
    const daemon = container.querySelector('[data-footer-part="daemon"]');
    expect(daemon).toHaveAttribute("data-footer-hidden", "measuring");
    expect(daemon).toHaveAttribute("inert");
    expect(screen.queryByRole("button", { name: "Daemon" })).not.toBeInTheDocument();
    act(() => {
      for (const callback of frames.splice(0)) callback(0);
    });
    expect(daemon).toHaveAttribute("data-footer-hidden", "overflow");
    expect(screen.getByRole("button", { name: "More status items" })).toBeInTheDocument();
  });

  it("keeps fitting controls in a narrow parent without a word", async () => {
    const { container, observed } = measuredFooter(375);
    await screen.findByRole("button", { name: "Version" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument());
    for (const name of ["Version", "Daemon", "Update", "Health", "Clock"])
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument();
    expect(container.querySelector("[data-footer-word]")).toBeNull();
    expect(observed.size).toBeGreaterThan(0);
  });

  it("gives the word beside an icon away before any control, and takes it back when there is room again", async () => {
    const { container, resize } = measuredFooter(
      340,
      undefined,
      <button type="button" aria-label="Suggest">
        <FooterWord first>Suggest</FooterWord>
      </button>,
    );
    const shown = () =>
      container.querySelector<HTMLElement>("[data-footer-word]")?.parentElement?.style.width !== "0px";
    const all = () => screen.queryByRole("button", { name: "More status items" }) === null;
    await screen.findByRole("button", { name: "Suggest" });
    expect([shown(), all()]).toEqual([true, true]);
    await resize(300);
    await waitFor(() => expect([shown(), all()]).toEqual([false, true]));
    await resize(220);
    await waitFor(() => expect([shown(), all()]).toEqual([false, false]));
    await resize(340);
    await waitFor(() => expect([shown(), all()]).toEqual([true, true]));
  });

  it("says the name beside an icon while there is room: first of what needs attention, and never moved by its pane", async () => {
    const user = userEvent.setup();
    const { container, resize } = measuredFooter(
      520,
      <FooterItem label="Background service" state="warn" icon={ListChecks}>
        <p>It stopped.</p>
      </FooterItem>,
      <FooterItem label="Updates are off here" state="off" icon={RefreshCw}>
        <p>Nothing to do.</p>
      </FooterItem>,
    );
    const words = () =>
      [...container.querySelectorAll<HTMLElement>("[data-footer-word]")]
        .filter((word) => word.parentElement?.style.width !== "0px")
        .map((word) => word.textContent);
    await waitFor(() => expect(words()).toEqual(["Background service", "Updates are off here"]));
    await resize(400);
    await waitFor(() => expect(words()).toEqual(["Background service"]));
    // An open pane keeps its item in the bar; it does not take the word of another one away.
    await user.click(screen.getByRole("button", { name: "Updates are off here, off" }));
    await resize(400);
    expect(words()).toEqual(["Background service"]);
    await resize(330);
    await waitFor(() => expect(words()).toEqual([]));
    expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument();
  });

  it("has no words in a phone's bar, and hides nothing for one that still stands there", async () => {
    const updates = (
      <FooterItem label="Updates are off here" state="off" icon={RefreshCw}>
        <p>Nothing to do.</p>
      </FooterItem>
    );
    const { container, rerender, resize } = measuredFooter(340, undefined, updates);
    const shown = () => container.querySelector<HTMLElement>("[data-footer-word]")?.parentElement?.style.width === "";
    await waitFor(() => expect(shown()).toBe(true));
    const hidden = new Set<string>();
    const watch = new MutationObserver(() => {
      for (const part of container.querySelectorAll<HTMLElement>('[data-footer-hidden="overflow"]'))
        hidden.add(part.dataset.footerPart ?? "");
    });
    watch.observe(container, { subtree: true, attributes: true, attributeFilter: ["data-footer-hidden"] });
    // The phone's wider gaps leave room for every icon, but not for the word that is there from before.
    rerender(
      <FooterLayout thumb style={{ columnGap: 20, padding: 0, borderWidth: 0 }}>
        {["version", "daemon"].map((id) => (
          <FooterPart key={id} id={id} pinned>
            <button type="button">{id}</button>
          </FooterPart>
        ))}
        <FooterPart key="update" id="update" priority={100}>
          {updates}
        </FooterPart>
        {["health", "clock"].map((id) => (
          <FooterPart key={id} id={id}>
            <button type="button">{id}</button>
          </FooterPart>
        ))}
        <FooterMore />
      </FooterLayout>,
    );
    await resize(340);
    await waitFor(() => expect(shown()).toBe(false));
    watch.disconnect();
    expect([...hidden]).toEqual([]);
  });

  it("shows what a voice command can say: a sign's own text and its word are two words", async () => {
    measuredFooter(
      520,
      undefined,
      <FooterItem label="Heinzels" triggerLabel="3 Heinzels" word="Heinzels" state="off" content={<b>3</b>} />,
    );
    const button = await screen.findByRole("button", { name: "3 Heinzels, off" });
    expect(button).toHaveTextContent(/^3 Heinzels$/);
  });

  it("says a name under More once, also of an item that had it beside its icon in the bar", async () => {
    const { resize } = measuredFooter(
      520,
      <FooterItem label="Background service" state="off" icon={ListChecks}>
        <p>It runs.</p>
      </FooterItem>,
    );
    await screen.findByRole("button", { name: "Background service, off" });
    await resize(150);
    fireEvent.click(await screen.findByRole("button", { name: "More status items" }));
    const more = within(screen.getByRole("region", { name: "More status items" }));
    await more.findByRole("button", { name: "Background service, off" });
    expect(more.getAllByText(/Background service/, { ignore: ".sr-only" })).toHaveLength(1);
    expect(more.getByText("Background service, off", { ignore: ".sr-only" })).toBeInTheDocument();
  });

  it("lists an item under More as one row: its word is back, and the name of the others presses their only button", async () => {
    const suggest = vi.fn();
    const daemon = vi.fn();
    const { container } = measuredFooter(
      150,
      <button type="button" aria-label="Daemon" onClick={daemon}>
        <span className="sr-only">Daemon</span>
      </button>,
      <button type="button" aria-label="Suggest" onClick={suggest}>
        <FooterWord first>Suggest</FooterWord>
      </button>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "More status items" }));
    const more = within(screen.getByRole("region", { name: "More status items" }));
    const item = await more.findByRole("button", { name: "Suggest" });
    expect(more.getAllByText("Suggest"), "no heading beside the word").toHaveLength(1);
    expect(item.querySelector("[data-footer-word]")?.parentElement?.style.width).toBe("");
    fireEvent.click(more.getByText("Suggest"));
    expect(suggest).toHaveBeenCalledTimes(1);
    fireEvent.click(more.getByText("Daemon", { ignore: ".sr-only" }));
    expect(daemon).toHaveBeenCalledTimes(1);
    expect(container.querySelector("[data-footer-part='update'] button")).toBeNull();
  });

  it("updates overflow immediately when a retained footer is revealed in another host", async () => {
    const { relocate } = measuredFooter(220);
    await screen.findByRole("button", { name: "More status items" });
    relocate(500);
    expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Daemon" })).toBeInTheDocument();
    relocate(220);
    expect(screen.getByRole("button", { name: "More status items" })).toBeInTheDocument();
  });

  it("keeps keyboard focus reachable when resize moves a control into More and restores it when space returns", async () => {
    const { resize } = measuredFooter(375);
    await screen.findByRole("button", { name: "Version" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument());
    screen.getByRole("button", { name: "Daemon" }).focus();
    await resize(220);
    await waitFor(() => expect(screen.getByRole("button", { name: "More status items" })).toHaveFocus());
    expect(screen.queryByRole("button", { name: "Daemon" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Update" })).toBeInTheDocument();
    await resize(500);
    await waitFor(() => expect(screen.getByRole("button", { name: "Daemon" })).toHaveFocus());
    expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument();
  });

  it("gives an item the same thumb size in the footer and under More, so that it never flips between them", async () => {
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      return new DOMRect(0, 0, this.tagName === "FOOTER" ? 70 : this.hasAttribute("data-footer-content") ? 36 : 0, 24);
    });
    render(
      <FooterLayout thumb style={{ columnGap: 2, padding: 0, borderWidth: 0 }}>
        <FooterPart id="meeting" pinned>
          <button type="button">Meeting</button>
        </FooterPart>
        <FooterPart id="health" priority={90}>
          <button type="button">Health</button>
        </FooterPart>
        <FooterMore />
      </FooterLayout>,
    );
    const health = () => document.querySelector('[data-footer-content="health"]') as HTMLElement;
    const more = await screen.findByRole("button", { name: "More status items" });
    const inFooter = health().className;
    expect(inFooter).toContain("[&_button]:min-w-9");
    await userEvent.click(more);
    const list = await screen.findByRole("region", { name: "More status items" });
    await waitFor(() => expect(list).toContainElement(health()));
    expect(health().className).toBe(inFooter);
  });

  it("promotes a hidden failure even when its dimensions do not change", async () => {
    const { container } = measuredFooter(220);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Daemon" })).not.toBeInTheDocument());
    const daemon = container.querySelector<HTMLElement>('[data-footer-part="daemon"] button');
    await act(() => {
      daemon?.setAttribute("data-state", "bad");
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Daemon" })).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Update" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Clock" })).toBeInTheDocument();
  });

  it("keeps an open pane when a failure arrives, and makes room for the failure once it is closed", async () => {
    const { container } = measuredFooter(
      220,
      undefined,
      <FooterItem label="Updates" state="ok" text="Updates">
        <p>What is new</p>
      </FooterItem>,
    );
    const updates = await screen.findByRole("button", { name: "Updates" });
    await waitFor(() => expect(screen.queryByRole("button", { name: "Daemon" })).not.toBeInTheDocument());
    fireEvent.click(updates);
    const pane = await screen.findByRole("region", { name: "Updates" });
    const frame = () => act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
    await act(() => {
      container.querySelector('[data-footer-part="daemon"] button')?.setAttribute("data-state", "bad");
    });
    await frame();
    await frame();
    expect(pane).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Daemon" })).not.toBeInTheDocument();
    fireEvent.click(updates);
    await waitFor(() => expect(screen.getByRole("button", { name: "Daemon" })).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Updates" })).not.toBeInTheDocument();
  });
});

describe("single-instance overflow", () => {
  it("leaves an item in More while the pane that was opened there is open", async () => {
    const { resize, popup, trigger } = await pinnedInMore();
    await resize(220);
    await act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
    expect(popup).toContainElement(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
  });

  it("opens More and pins a pane the owner asks for while it is hidden", async () => {
    measuredFooter(220, <Asked />);
    await screen.findByRole("button", { name: "More status items" });
    expect(screen.queryByRole("button", { name: "Check for updates" })).not.toBeInTheDocument();
    act(() => {
      window.dispatchEvent(new Event("test:ask"));
    });
    expect(await screen.findByRole("button", { name: "Check for updates" })).toBeInTheDocument();
  });

  it("anchors More above its trigger independently of asynchronously growing rows", async () => {
    measuredFooter(220);
    const more = await screen.findByRole("button", { name: "More status items" });
    const original = vi.mocked(Element.prototype.getBoundingClientRect).getMockImplementation();
    vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
      if (this === more) return new DOMRect(200, 700, 24, 24);
      if (this.matches('section[aria-label="More status items"]'))
        return new DOMRect(0, 0, 288, 18 + this.childElementCount * 56);
      return original?.call(this) ?? new DOMRect();
    });
    fireEvent.click(more);
    const popup = screen.getByRole("region", { name: "More status items" });
    expect(popup.childElementCount).toBeGreaterThan(0);
    expect(popup.style.top).toBe("694px");
    expect(popup).toHaveClass("-translate-y-full");
  });

  it("focuses the More list without opening a detail over its other controls", async () => {
    const user = userEvent.setup();
    measuredFooter(
      220,
      <FooterItem
        label="Daemon"
        state="ok"
        text="Daemon"
        actions={<PaneAction icon={ListChecks}>Inspect jobs</PaneAction>}
      >
        <p>Running</p>
      </FooterItem>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "More status items" }));
    const popup = await screen.findByRole("region", { name: "More status items" });
    await waitFor(() => expect(popup).toHaveFocus());
    const trigger = within(popup).getByRole("button", { name: "Daemon" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("region", { name: "Daemon" })).not.toBeInTheDocument();
    await user.tab();
    expect(trigger).toHaveFocus();
    expect(await screen.findByRole("region", { name: "Daemon" })).toBeInTheDocument();
  });

  it("does not take focus back when the person already moved into a detail", async () => {
    const user = userEvent.setup();
    measuredFooter(
      220,
      <FooterItem
        label="Daemon"
        state="ok"
        text="Daemon"
        actions={<PaneAction icon={ListChecks}>Inspect</PaneAction>}
      />,
    );
    const more = await screen.findByRole("button", { name: "More status items" });
    // Hold the frame in which the opened list takes focus: a busy page delivers it after the next click or key.
    const held: FrameRequestCallback[] = [];
    const frames = vi.spyOn(window, "requestAnimationFrame").mockImplementation((callback) => held.push(callback));
    await user.click(more);
    const list = await screen.findByRole("region", { name: "More status items" });
    await user.click(within(list).getByRole("button", { name: "Daemon" }));
    const action = within(await screen.findByRole("region", { name: "Daemon" })).getByRole("button", {
      name: "Inspect",
    });
    action.focus();
    expect(held.length).toBeGreaterThan(0);
    frames.mockRestore();
    act(() => {
      for (const callback of held) callback(performance.now());
    });
    expect(action).toHaveFocus();
  });

  it("keeps the focus in the pinned pane when the last items move out of More", async () => {
    const { user, resize, popup, trigger } = await pinnedInMore();
    await resize(500);
    await waitFor(() => expect(popup).not.toBeInTheDocument());
    expect(screen.getByRole("region", { name: "Computer resources" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
  });

  it("keeps the pinned trigger focused when the last items move out of More", async () => {
    const { user, resize, popup, trigger } = await pinnedInMore();
    act(() => trigger.focus());
    await resize(500);
    await waitFor(() => expect(popup).not.toBeInTheDocument());
    expect(trigger).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("returns focus to the pinned trigger when the footer was not shown yet during the move", async () => {
    const { user, resize, popup, trigger } = await pinnedInMore();
    act(() => trigger.focus());
    // Between the phone and the desktop layout the footer has no box for a moment, and a browser refuses the focus.
    const refused = vi.spyOn(trigger, "focus").mockImplementationOnce(() => {});
    await resize(500);
    await waitFor(() => expect(popup).not.toBeInTheDocument());
    expect(refused).toHaveBeenCalled();
    await waitFor(() => expect(trigger).toHaveFocus());
    await user.keyboard("{Escape}");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("parks unresolved parts without phantom gaps or a spurious More row", async () => {
    const { container } = measuredFooter(220, <Empty />);
    await waitFor(() =>
      expect(container.querySelector('[data-footer-part="daemon"]')).toHaveAttribute("data-footer-hidden", "empty"),
    );
    expect(screen.queryByRole("button", { name: "More status items" })).not.toBeInTheDocument();
  });

  it("closes a hidden detail and keeps its one live control usable inside the portaled More list", async () => {
    const action = vi.fn();
    const { resize } = measuredFooter(
      500,
      <FooterItem
        label="Daemon"
        state="ok"
        text="Daemon"
        actions={
          <PaneAction icon={ListChecks} onClick={action}>
            Inspect jobs
          </PaneAction>
        }
      >
        <p>Running</p>
      </FooterItem>,
    );
    const original = await screen.findByRole("button", { name: "Daemon" });
    fireEvent.click(original);
    expect(await screen.findByRole("region", { name: "Daemon" })).toBeInTheDocument();
    await resize(220);
    await waitFor(() => expect(screen.queryByRole("region", { name: "Daemon" })).not.toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "More status items" }));
    const popup = await screen.findByRole("region", { name: "More status items" });
    expect(within(popup).getByRole("button", { name: "Daemon" })).toBe(original);
    fireEvent.click(original);
    const details = await screen.findByRole("region", { name: "Daemon" });
    fireEvent.mouseDown(within(details).getByRole("button", { name: "Inspect jobs" }));
    fireEvent.click(within(details).getByRole("button", { name: "Inspect jobs" }));
    expect(action).toHaveBeenCalledOnce();
    expect(popup).toBeInTheDocument();
    fireEvent.keyDown(original, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("region", { name: "Daemon" })).not.toBeInTheDocument());
    expect(popup).toBeInTheDocument();
    fireEvent.keyDown(original, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("region", { name: "More status items" })).not.toBeInTheDocument());
    expect(screen.getByRole("button", { name: "More status items" })).toHaveFocus();
  });

  it("dismisses the detail and More on navigation without moving focus back to the footer", async () => {
    const user = userEvent.setup();
    const destination = render(<h1 tabIndex={-1}>Jobs</h1>).getByRole("heading", { name: "Jobs" });
    measuredFooter(
      220,
      <FooterItem
        label="Daemon"
        state="ok"
        text="Daemon"
        actions={
          <PaneAction icon={ListChecks} leaves onClick={() => destination.focus()}>
            Inspect jobs
          </PaneAction>
        }
      />,
    );
    const more = await screen.findByRole("button", { name: "More status items" });
    await user.click(more);
    const list = await screen.findByRole("region", { name: "More status items" });
    await user.click(within(list).getByRole("button", { name: "Daemon" }));
    const pane = await screen.findByRole("region", { name: "Daemon" });
    within(pane).getByRole("button", { name: "Inspect jobs" }).focus();
    await user.keyboard("{Enter}");
    expect(pane).not.toBeInTheDocument();
    expect(list).not.toBeInTheDocument();
    expect(destination).toHaveFocus();
  });

  it("moves only hidden controls into More without remounting or resetting their state", async () => {
    const mounted = vi.fn();
    const { resize } = measuredFooter(500, <Counter mounted={mounted} />);
    const original = await screen.findByRole("button", { name: "Daemon 0" });
    fireEvent.click(original);
    await resize(220);
    const more = await screen.findByRole("button", { name: "More status items" });
    fireEvent.click(more);
    const popup = await screen.findByRole("region", { name: "More status items" });
    expect(within(popup).getByRole("button", { name: "Daemon 1" })).toBe(original);
    expect(within(popup).queryByRole("button", { name: "Update" })).not.toBeInTheDocument();
    expect(within(popup).queryByRole("button", { name: "Clock" })).not.toBeInTheDocument();
    fireEvent.click(original);
    fireEvent.keyDown(original, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("region", { name: "More status items" })).not.toBeInTheDocument());
    await resize(500);
    expect(await screen.findByRole("button", { name: "Daemon 2" })).toBe(original);
    expect(mounted).toHaveBeenCalledOnce();
    expect(document.body.textContent).not.toContain("🐻");
  });
});
