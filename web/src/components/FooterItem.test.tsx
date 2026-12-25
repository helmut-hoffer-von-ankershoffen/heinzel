import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Play } from "lucide-react";
import { afterEach, expect, it, vi } from "vitest";
import { FooterItem, footerPaneProblems, paneStructureProblems } from "./FooterItem";
import { FOOTER_RELOCATED } from "./FooterLayout";
import { PaneAction, PaneActions } from "./PaneActions";

const clients: QueryClient[] = [];
afterEach(() => {
  for (const client of clients.splice(0)) client.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function LateQuery({ facts }: { facts: Promise<string> }) {
  const { data } = useQuery({ queryKey: ["footer-child-facts"], queryFn: () => facts });
  return data ? <p data-late-facts>{data}</p> : null;
}

function Example({ facts, onRender, onRun }: { facts: Promise<string>; onRender: () => void; onRun: () => void }) {
  onRender();
  return (
    <FooterItem
      label="Runtime facts"
      state="ok"
      text="Inspect"
      actions={
        <PaneAction icon={Play} onClick={onRun}>
          Run action
        </PaneAction>
      }
    >
      <LateQuery facts={facts} />
    </FooterItem>
  );
}

it("keeps a footer action fixed at child-only query mutation delivery before resize observation", async () => {
  vi.stubGlobal(
    "visualViewport",
    Object.assign(new EventTarget(), { width: 360, height: 640, offsetLeft: 0, offsetTop: 0 }),
  );
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe = vi.fn();
      disconnect = vi.fn();
    },
  );
  let publish: (value: string) => void = () => {};
  const facts = new Promise<string>((resolve) => {
    publish = resolve;
  });
  const parentRender = vi.fn();
  const run = vi.fn();
  const measured = vi.fn();
  const disconnected = vi.spyOn(MutationObserver.prototype, "disconnect");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  clients.push(client);
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.tagName === "SPAN" && this.dataset.state === "ok") return new DOMRect(320, 600, 24, 24);
    const pane = this.closest(".viewport-popover") as HTMLElement | null;
    if (pane) {
      const height = pane.querySelector("[data-late-facts]") ? 194 : 150;
      const top = Number.parseFloat(pane.style.top) || 0;
      if (this === pane) {
        measured();
        return new DOMRect(0, top, 288, height);
      }
      return new DOMRect(0, top + height - 30, 100, 24);
    }
    return new DOMRect();
  });
  const user = userEvent.setup();
  const { unmount } = render(
    <QueryClientProvider client={client}>
      <Example facts={facts} onRender={parentRender} onRun={run} />
    </QueryClientProvider>,
  );
  await user.click(screen.getByRole("button", { name: "Runtime facts" }));
  const action = screen.getByRole("button", { name: "Run action" });
  await user.pointer({ target: action, keys: "[MouseLeft>]" });
  const before = action.getBoundingClientRect().y;
  const measuredBefore = measured.mock.calls.length;
  const delivery = new Promise<number>((resolve) => {
    const observer = new MutationObserver(() => {
      if (!document.querySelector("[data-late-facts]")) return;
      observer.disconnect();
      resolve(action.getBoundingClientRect().y);
    });
    observer.observe(document.body, { subtree: true, childList: true, characterData: true });
  });
  publish("Additional runtime details");
  expect(await delivery).toBe(before);
  await Promise.resolve();
  expect(measured).toHaveBeenCalledTimes(measuredBefore + 1);
  await user.pointer({ target: action, keys: "[/MouseLeft]" });
  expect(run).toHaveBeenCalledOnce();
  expect(parentRender).toHaveBeenCalledOnce();
  const disconnectedBefore = disconnected.mock.calls.length;
  unmount();
  expect(disconnected).toHaveBeenCalledTimes(disconnectedBefore + 1);
});

it("keeps a pressed action under the pointer when the footer moves its icon, then follows the icon", () => {
  vi.useFakeTimers();
  let icon = 549;
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
    if (this.tagName === "SPAN" && this.dataset.state === "ok") return new DOMRect(icon, 700, 32, 32);
    return this.matches(".viewport-popover") ? new DOMRect(0, 0, 288, 150) : new DOMRect();
  });
  const moveIcon = (by: number) => {
    icon += by;
    fireEvent(window, new Event(FOOTER_RELOCATED));
  };
  try {
    render(
      <FooterItem
        label="Updates"
        state="ok"
        text="Updates"
        actions={
          <PaneAction icon={Play} onClick={() => {}}>
            Update
          </PaneAction>
        }
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Updates" }));
    const action = screen.getByRole("button", { name: "Update" });
    const left = () => Number.parseFloat((action.closest(".viewport-popover") as HTMLElement).style.left);
    expect(left()).toBe(293);
    // Not pressed, the pane stays with its icon.
    moveIcon(10);
    expect(left()).toBe(303);
    // A late answer took the name beside another icon: this one moves while the button is down.
    fireEvent.pointerDown(action, { button: 0, isPrimary: true });
    moveIcon(195);
    expect(left()).toBe(303);
    // A finger's click comes a moment after its release, and must still find the button.
    fireEvent.pointerUp(action, { button: 0, isPrimary: true });
    vi.advanceTimersByTime(100);
    expect(left()).toBe(303);
    vi.advanceTimersByTime(1000);
    expect(left()).toBe(498);
  } finally {
    vi.useRealTimers();
  }
});

it("keeps a pinned footer pane above a neighbouring hover preview", async () => {
  const user = userEvent.setup();
  render(
    <>
      <FooterItem label="Calendar" state="ok" text="Calendar">
        <p>Meeting details</p>
      </FooterItem>
      <FooterItem label="Daemon" state="off" text="Daemon">
        <p>Service details</p>
      </FooterItem>
    </>,
  );
  await user.click(screen.getByRole("button", { name: "Calendar" }));
  await user.hover(screen.getByRole("button", { name: "Daemon" }));
  expect(screen.getByRole("region", { name: "Calendar" }).parentElement).toHaveClass(
    "z-[calc(var(--layer-popover,40)+1)]",
  );
  expect(screen.getByRole("region", { name: "Daemon" }).parentElement).toHaveClass("z-[var(--layer-popover,40)]");
});

it("opens for a mouse that moves onto it, not for one it appears under", async () => {
  render(<FooterItem label="Audio" state="off" text="Audio" />);
  const button = screen.getByRole("button", { name: "Audio" });
  // What a browser sends when the pane that covered the button closes: the resting mouse is now over it.
  fireEvent.pointerOver(button, { pointerType: "mouse" });
  fireEvent.mouseOver(button);
  expect(screen.queryByRole("region", { name: "Audio" })).not.toBeInTheDocument();
  fireEvent.pointerMove(button, { pointerType: "mouse" });
  expect(screen.getByRole("region", { name: "Audio" })).toBeInTheDocument();
});

it("closes at the second tap on a touch screen", async () => {
  const user = userEvent.setup();
  render(<FooterItem label="Audio" state="off" text="Audio" />);
  const button = screen.getByRole("button", { name: "Audio" });
  const tap = async () => {
    fireEvent.pointerMove(button, { pointerType: "touch" });
    fireEvent.mouseOver(button); // phones add the mouse events of a click after the touch
    await user.pointer({ target: button, keys: "[TouchA]" });
  };
  await tap();
  expect(screen.getByRole("region", { name: "Audio" })).toBeInTheDocument();
  await tap();
  expect(screen.queryByRole("region", { name: "Audio" })).not.toBeInTheDocument();
});

it("keeps a steady footer value at a fixed digit width that never shrinks", () => {
  const { rerender } = render(<FooterItem label="Clock" state="ok" text="08:32:41" steady />);
  const text = () => screen.getByText(/\d/);
  const button = () => screen.getByRole("button");
  expect(button().className).toContain("tabular-nums");
  expect(button().className).toContain("font-mono");
  expect(text().style.minWidth).toBe("8ch");
  rerender(<FooterItem label="Clock" state="ok" text="08:32:42" steady />);
  expect(text().style.minWidth).toBe("8ch");
  rerender(<FooterItem label="Clock" state="ok" text="Mon 08:32:42" steady />);
  expect(text().style.minWidth).toBe("12ch");
  rerender(<FooterItem label="Clock" state="ok" text="08:32:43" steady />);
  expect(text().style.minWidth).toBe("12ch");
});

it("leaves an ordinary footer text item unconstrained", () => {
  render(<FooterItem label="Plain" state="ok" text="Inspect" />);
  expect(screen.getByRole("button").className).not.toContain("tabular-nums");
  expect(screen.getByText("Inspect").style.minWidth).toBe("");
});

it("names every way a pane breaks its structure: actions outside the bottom row, content after it, two rows", () => {
  const icon = '<svg aria-hidden="true"></svg>';
  const pane = document.createElement("section");
  pane.innerHTML =
    '<p>Facts</p><a href="/chat">Open chat</a>' +
    `<div data-pane-actions="" data-words="lead"><button type="button" data-pane-action="text">${icon}Create</button></div>` +
    '<div data-pane-actions=""></div><p>Late</p>';
  expect(paneStructureProblems(pane)).toEqual([
    "2 action rows; a pane has one",
    '"Open chat" is outside the action row',
    "content follows the action row",
  ]);
  pane.innerHTML =
    '<p>Facts</p><button type="button" role="switch" aria-label="On"></button>' +
    `<div data-pane-actions="" data-words="lead"><button type="button" data-pane-action="text">${icon}Create</button>` +
    `<a href="/" data-pane-action="icon" aria-label="Open chat" title="Open chat">${icon}</a></div>`;
  expect(paneStructureProblems(pane)).toEqual([]);
});

it("rejects a text-only, hand-made or unnamed action, words beyond the lead, and a wrapped row", () => {
  const pane = document.createElement("section");
  pane.innerHTML =
    '<div data-pane-actions="" data-words="lead"><button type="button" data-pane-action="text">Create</button>' +
    '<a href="/">Open chat</a><button type="button" data-pane-action="icon"><svg></svg></button>' +
    '<button type="button" data-pane-action="text"><svg></svg>Logs</button></div>';
  expect(paneStructureProblems(pane)).toEqual([
    '"Create" has no icon',
    '"Open chat" is not a PaneAction',
    '"" is icon-only without a name and tooltip',
    '"Logs" shows words; only the lead does',
  ]);
  pane.innerHTML =
    '<div data-pane-actions="" data-words="lead"><button type="button" data-pane-action="icon" aria-label="A" title="A"><svg></svg></button></div>';
  expect(paneStructureProblems(pane)).toEqual(['"A" is the lead without its words']);
  pane.innerHTML =
    '<div data-pane-actions="" data-words="none"><button type="button" data-pane-action="icon" aria-label="A" title="A"><svg></svg></button>' +
    '<button type="button" data-pane-action="icon" aria-label="B" title="B"><svg></svg></button></div>';
  for (const [index, button] of pane.querySelectorAll("button").entries())
    button.getBoundingClientRect = () => new DOMRect(0, 100 + 36 * index, 32, 32);
  expect(paneStructureProblems(pane)).toEqual(["the actions wrap onto 2 lines"]);
});

it("fails loudly in development when an open pane draws a button in its content, unless it is freeform", async () => {
  const user = userEvent.setup();
  const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const stray = (
    <FooterItem label="Stray" state="ok" text="Stray">
      <button type="button">Do it</button>
    </FooterItem>
  );
  const view = render(stray);
  await expect(user.click(screen.getByRole("button", { name: "Stray" }))).rejects.toThrow(/Action structure/);
  view.unmount();
  errors.mockRestore();
  render(
    <FooterItem label="Version" state="off" text="Version" freeform="Release notes are prose with their own links.">
      <a href="/notes">Notes</a>
    </FooterItem>,
  );
  await user.click(screen.getByRole("button", { name: "Version" }));
  expect(screen.getByRole("link", { name: "Notes" })).toBeVisible();
});

it("keeps a footer pane's one row in its frame and underlines nothing", () => {
  const icon = '<svg aria-hidden="true"></svg>';
  const pane = document.createElement("section");
  const row = (frame: boolean) =>
    `<fieldset data-pane-actions=""${frame ? ' data-pane-frame=""' : ""} data-words="lead">` +
    `<button type="button" data-pane-action="text">${icon}Open</button></fieldset>`;
  pane.innerHTML = `<p>Facts</p>${row(true)}`;
  expect(footerPaneProblems(pane)).toEqual([]);
  // A row the content draws for itself (a switch's Share and Open) sits indented, apart from the frame's.
  pane.innerHTML = `<div class="px-1.5"><p>Facts</p>${row(false)}</div>`;
  expect(footerPaneProblems(pane)).toEqual([
    'an action row inside the content ("Open"); pass its actions to FooterItem',
  ]);
  pane.innerHTML = `<p class="text-xs underline">Read more</p><p class="hover:underline no-underline">Fine</p>${row(true)}`;
  expect(footerPaneProblems(pane)).toEqual(['"Read more" is underlined like a text link']);
});

it("fails loudly in development when an open pane draws its own action row in the content", async () => {
  const user = userEvent.setup();
  const errors = vi.spyOn(console, "error").mockImplementation(() => undefined);
  const nested = (
    <FooterItem label="Nested" state="ok" text="Nested">
      <PaneActions>
        <PaneAction icon={Play} onClick={() => undefined}>
          Run
        </PaneAction>
      </PaneActions>
    </FooterItem>
  );
  render(nested);
  await expect(user.click(screen.getByRole("button", { name: "Nested" }))).rejects.toThrow(/inside the content/);
  errors.mockRestore();
});

it("is tall and wide enough to hit, and has a name when no pane may open to say it", () => {
  const item = (quiet: boolean) => <FooterItem label="Calendar" state="off" icon={Play} quiet={quiet} />;
  const { rerender } = render(item(false));
  const button = screen.getByRole("button", { name: "Calendar, off" });
  expect(button).toHaveClass("h-8", "min-w-8");
  expect(button).not.toHaveAttribute("title");
  rerender(item(true));
  expect(button).toHaveAttribute("title", "Calendar");
});
