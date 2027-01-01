import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { addressUrl, BrowserPanel, externalBrowserLabel, externalBrowserUrl } from "./BrowserPanel";

afterEach(() => {
  Reflect.deleteProperty(window, "heinzelDesktop");
});
it("shows native automatic loading and a failed reload until a successful retry", async () => {
  let status = "ready";
  let fail = true;
  let statePolls = 0;
  const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
    if (action === "reload" && fail) throw new Error("reload refused");
    if (action === "state") statePolls += 1;
    return { status, url: "https://example.com/" };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const reload = await screen.findByRole("button", { name: "Reload the website" });
  await waitFor(() => expect(reload).toBeEnabled());
  status = "loading";
  await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "true"), { timeout: 2500 });
  expect(reload.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
  status = "ready";
  await waitFor(() => expect(reload).toHaveAttribute("aria-busy", "false"), { timeout: 2500 });
  fireEvent.click(reload);
  const failed = await screen.findByRole("button", { name: "Reload the website — Refresh failed" });
  expect(failed.querySelector("svg")).toHaveClass("text-bad");
  const pollsAtFailure = statePolls;
  await waitFor(() => expect(statePolls).toBeGreaterThan(pollsAtFailure), { timeout: 1500 });
  expect(screen.getByRole("button", { name: "Reload the website — Refresh failed" })).toBeVisible();
  fail = false;
  fireEvent.click(failed);
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Reload the website" }).querySelector("svg")).not.toHaveClass("text-bad"),
  );
});
it("ignores a ready poll that was already in flight when reload returned loading", async () => {
  let resolveStale!: (state: { status: string; selected: string; revision: number; url: string }) => void;
  let held = false;
  const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
    if (action === "state" && !held) {
      held = true;
      return await new Promise<{ status: string; selected: string; revision: number; url: string }>((resolve) => {
        resolveStale = resolve;
      });
    }
    if (action === "reload") return { status: "loading", selected: "tab-1", revision: 2, url: "https://example.com/" };
    return { status: "ready", selected: "tab-1", revision: 1, url: "https://example.com/" };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const reload = await screen.findByRole("button", { name: "Reload the website" });
  await waitFor(() => expect(reload).toBeEnabled());
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "state" }));
  fireEvent.click(reload);
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "Reload the website" })).toHaveAttribute("aria-busy", "true"),
  );
  await act(async () => resolveStale({ status: "ready", selected: "tab-1", revision: 1, url: "https://example.com/" }));
  expect(screen.getByRole("button", { name: "Reload the website" })).toHaveAttribute("aria-busy", "true");
});
it("ignores a rejected reload reply after a newer address navigation", async () => {
  let rejectReload!: (error: Error) => void;
  const browser = vi.fn(async ({ action, url }: Record<string, unknown>) => {
    if (action === "reload")
      return await new Promise<never>((_resolve, reject) => {
        rejectReload = reject;
      });
    if (action === "navigate") return { status: "ready", selected: "tab-1", revision: 3, url };
    return { status: "ready", selected: "tab-1", revision: 1, url: "https://example.com/" };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const reload = await screen.findByRole("button", { name: "Reload the website" });
  await waitFor(() => expect(reload).toBeEnabled());
  fireEvent.click(reload);
  const address = screen.getByRole("textbox", { name: "Website address" });
  fireEvent.change(address, { target: { value: "https://new.example/" } });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "navigate", url: "https://new.example/" }));
  await act(async () => rejectReload(new Error("stale reload refused")));
  expect(screen.getByRole("button", { name: "Reload the website" }).querySelector("svg")).not.toHaveClass("text-bad");
});
it("web mode supplies an explicit safe external link without an iframe or disabled browser promise", () => {
  const { container } = render(<BrowserPanel active onClose={vi.fn()} />);
  const link = screen.getByRole("link", { name: "Open in a new browser tab" });
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(container.querySelector("iframe, webview")).toBeNull();
  expect(screen.getByText(/Browsing inside this panel needs the desktop app/)).toBeVisible();
  fireEvent.change(screen.getByRole("textbox", { name: "Website address" }), {
    target: { value: "javascript:alert(1)" },
  });
  expect(screen.queryByRole("link", { name: "Open in a new browser tab" })).toBeNull();
});
it.each(["file:///etc/passwd", "http://example.com", "https://user:secret@example.com", "javascript:alert(1)"])(
  "external link refuses %s",
  (value) => {
    expect(externalBrowserUrl(value)).toBeNull();
  },
);
it("native controls send only explicit navigation and hide, not close, on unmount", async () => {
  const browser = vi.fn(async ({ action }: Record<string, unknown>) =>
    action === "navigate" ? { status: "ready", url: "https://example.com/page" } : { status: "empty" },
  );
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  const view = render(<BrowserPanel active={false} onClose={vi.fn()} />);
  expect(browser).toHaveBeenCalledWith({ action: "hide" });
  expect(browser).not.toHaveBeenCalledWith(expect.objectContaining({ action: "navigate" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Website address" }), {
    target: { value: "https://example.com/page" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "navigate", url: "https://example.com/page" }));
  expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
  const reload = screen.getByRole("button", { name: "Reload the website" });
  await waitFor(() => expect(reload).toBeEnabled());
  fireEvent.click(reload);
  expect(browser).toHaveBeenCalledWith({ action: "reload" });
  view.unmount();
  expect(browser).toHaveBeenLastCalledWith({ action: "hide" });
  expect(browser).not.toHaveBeenCalledWith({ action: "close" });
});

it("switching away from the panel hides the page without closing it, so its state survives", async () => {
  const browser = vi.fn(async ({ action }: Record<string, unknown>) =>
    action === "navigate" ? { status: "ready", url: "https://example.com/page" } : { status: "ready" },
  );
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  const view = render(<BrowserPanel active onClose={vi.fn()} />);
  fireEvent.change(screen.getByRole("textbox", { name: "Website address" }), {
    target: { value: "https://example.com/page" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "navigate", url: "https://example.com/page" }));
  view.rerender(<BrowserPanel active={false} onClose={vi.fn()} />);
  await waitFor(() => expect(browser).toHaveBeenLastCalledWith({ action: "hide" }));
  view.rerender(<BrowserPanel active onClose={vi.fn()} />);
  expect(browser).not.toHaveBeenCalledWith({ action: "close" });
  expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue("https://example.com/page");
});

it("older desktop shells without the browser bridge keep the external-link fallback", () => {
  Object.defineProperty(window, "heinzelDesktop", { value: { lifecycle: vi.fn() }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(screen.getByRole("link", { name: "Open in a new browser tab" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open this address" })).toBeNull();
});

it("hides the native surface while a product popover is open and restores it when dismissed", async () => {
  const browser = vi.fn(async () => ({ status: "ready" }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  const bounds = new DOMRect(10, 20, 100, 200);
  const measure = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue(bounds);
  try {
    const view = render(<BrowserPanel active onClose={vi.fn()} />);
    const layout = { action: "layout", bounds: { x: 10, y: 20, width: 100, height: 200 } };
    expect(browser).toHaveBeenLastCalledWith(layout);

    const popover = document.createElement("div");
    popover.className = "viewport-popover";
    Object.defineProperty(popover, "getClientRects", { value: () => [bounds] });
    view.container.append(popover);
    await waitFor(() => expect(browser).toHaveBeenLastCalledWith({ action: "hide" }));

    popover.remove();
    await waitFor(() => expect(browser).toHaveBeenLastCalledWith(layout));
  } finally {
    measure.mockRestore();
  }
});

it("Open in default browser is available only once a page is open", async () => {
  let url = "";
  const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
    if (action === "navigate") url = "https://example.com/page";
    return { status: url ? "ready" : "empty", url };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active={false} onClose={vi.fn()} />);
  const tools = screen.getByRole("button", { name: "More browser actions" });
  expect(screen.queryByRole("button", { name: "Open in default browser" })).toBeNull();
  fireEvent.click(tools);
  const open = screen.getByRole("button", { name: "Open in default browser" });
  expect(open).toHaveAttribute("data-heinzel-browser-external");
  expect(open).toBeDisabled();
  expect(screen.queryByRole("button", { name: "Clear browsing data" })).toBeNull();
  fireEvent.change(screen.getByRole("textbox", { name: "Website address" }), {
    target: { value: "https://example.com/page" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  await waitFor(() => expect(open).toBeEnabled());
  fireEvent.click(open);
  expect(browser).toHaveBeenCalledWith({ action: "external" });
  fireEvent.keyDown(open, { key: "Escape" });
  expect(screen.queryByRole("button", { name: "Open in default browser" })).toBeNull();
  expect(tools).toHaveFocus();
  expect(screen.queryByText(/Sign-ins stay until you clear browsing data/)).toBeNull();
});
it.each([
  { canOpenSafari: true, owner: "person", url: "https://example.com/", offered: true },
  { owner: "person", url: "https://example.com/", offered: false },
  { canOpenSafari: false, owner: "person", url: "https://example.com/", offered: false },
  { canOpenSafari: true, owner: "agent:chat-1", url: "https://example.com/", offered: false },
  { canOpenSafari: true, owner: "person", url: "", offered: false },
])(
  "shows the in-app Safari action only for eligible native pages (%j)",
  async ({ canOpenSafari, owner, url, offered }) => {
    const status = url ? "ready" : "empty";
    const browser = vi.fn(async () => ({
      canOpenSafari,
      selected: "tab-1",
      status,
      url,
      tabs: [{ id: "tab-1", owner, url, title: "Website", selected: true, status }],
    }));
    Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
    render(<BrowserPanel active onClose={vi.fn()} />);
    await screen.findByRole("tab", { name: "Website" });
    fireEvent.click(screen.getByRole("button", { name: "More browser actions" }));
    expect(screen.getByRole("button", { name: "Open in default browser" })).toHaveAttribute(
      "data-heinzel-browser-external",
    );

    if (!offered) {
      expect(screen.queryByRole("button", { name: "Open in Safari here" })).toBeNull();
      return;
    }
    const safari = screen.getByRole("button", { name: "Open in Safari here" });
    expect(safari).toHaveAttribute("data-heinzel-browser-safari");
    expect(safari).toBeEnabled();
    browser.mockClear();
    fireEvent.click(safari);
    expect(browser).not.toHaveBeenCalled();
  },
);

it("names the default browser the desktop reports, with its icon", async () => {
  const icon = "data:image/png;base64,iVBORw0KGgo=";
  const browser = vi.fn(async () => ({
    status: "ready",
    url: "https://example.com/page",
    externalBrowser: { name: "Firefox", icon },
  }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active={false} onClose={vi.fn()} />);
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "state" }));
  fireEvent.click(screen.getByRole("button", { name: "More browser actions" }));
  const open = await screen.findByRole("button", { name: "Open in Firefox" });
  expect(open.querySelector("img[data-browser-icon]")).toHaveAttribute("src", icon);
  expect(screen.queryByRole("button", { name: "Open in default browser" })).toBeNull();
});

it("the external browser label falls back to the default browser when it cannot be detected", () => {
  expect(externalBrowserLabel(undefined)).toEqual({ label: "Open in default browser", icon: null });
  expect(externalBrowserLabel(null)).toEqual({ label: "Open in default browser", icon: null });
  expect(externalBrowserLabel({ name: "  " })).toEqual({ label: "Open in default browser", icon: null });
  expect(externalBrowserLabel({ name: "Safari" })).toEqual({ label: "Open in Safari", icon: null });
  // Only a small PNG data URL becomes the icon; anything else keeps the generic one.
  expect(externalBrowserLabel({ name: "Safari", icon: "https://tracker.example/icon.png" })).toEqual({
    label: "Open in Safari",
    icon: null,
  });
});

it("the address shows the active page after navigation without duplicating it below the toolbar", async () => {
  const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
    if (action === "navigate") return { status: "ready", url: "https://example.com/redirected" };
    return { status: "empty" };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const address = screen.getByRole("textbox", { name: "Website address" });
  // The page icon, when there is one, belongs inside the address field, not beside it.
  expect(address.closest("[data-browser-address]")).not.toBeNull();
  fireEvent.change(address, { target: { value: "example.com" } });
  expect(address).toHaveValue("example.com");
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  await waitFor(() => expect(address).toHaveValue("https://example.com/redirected"));
  expect(screen.queryByText("https://example.com/redirected")).toBeNull();
});

it("a completed navigation does not replace a newer address edit", async () => {
  let finishNavigation: ((result: { status: string; url: string }) => void) | undefined;
  const navigation = new Promise<{ status: string; url: string }>((resolve) => {
    finishNavigation = resolve;
  });
  const browser = vi.fn(async ({ action }: Record<string, unknown>) =>
    action === "navigate" ? navigation : { status: "empty" },
  );
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const address = screen.getByRole("textbox", { name: "Website address" });
  // The page icon, when there is one, belongs inside the address field, not beside it.
  expect(address.closest("[data-browser-address]")).not.toBeNull();
  fireEvent.change(address, { target: { value: "example.com" } });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  fireEvent.change(address, { target: { value: "next.example.com" } });
  expect(finishNavigation).toBeDefined();
  await act(async () => finishNavigation?.({ status: "ready", url: "https://example.com/redirected" }));
  expect(address).toHaveValue("next.example.com");
});

it.each([
  ["passkey", /Passkeys may not work in the built-in browser\. Choose another sign-in option/],
  ["no-device", /No device was found for this website/],
  ["clear-failed", /Browsing data could not be cleared/],
  ["popup-limit", /Close a tab, then try again/],
] as const)("a %s notice from the desktop is shown as a visible alert", async (notice, text) => {
  const browser = vi.fn(async () => ({ status: "ready", url: "https://accounts.example.com/", notice }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active={false} onClose={vi.fn()} />);
  expect(await screen.findByRole("alert")).toHaveTextContent(text);
});

it("web mode has no native browser controls", () => {
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "Open in browser" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Clear browsing data" })).toBeNull();
});

it("opens Browser settings and places the address action next to its field", () => {
  const browser = vi.fn(async () => ({ status: "empty" }));
  const settings = vi.fn();
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active={false} onClose={vi.fn()} onSettings={settings} />);
  const field = screen.getByRole("textbox", { name: "Website address" }).closest("[data-browser-address]");
  expect(field?.nextElementSibling).toBe(screen.getByRole("button", { name: "Open this address" }));
  fireEvent.click(screen.getByRole("button", { name: "More browser actions" }));
  fireEvent.click(screen.getByRole("button", { name: "Browser settings" }));
  expect(settings).toHaveBeenCalledOnce();
});

it("shows a refused native handoff until a new attempt, without exposing details", async () => {
  const browser = vi.fn(async () => ({ status: "ready", url: "https://example.com/" }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active={false} onClose={vi.fn()} />);
  fireEvent(window, new Event("heinzel-guest-external-failed"));
  expect(await screen.findByRole("alert")).toHaveTextContent("This page could not be opened in your browser.");
  fireEvent.click(screen.getByRole("button", { name: "Reload the website" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "reload" }));
  expect(screen.getByRole("alert")).not.toHaveTextContent("example.com");
  fireEvent(window, new Event("heinzel-guest-external-started"));
  expect(screen.queryByRole("alert")).toBeNull();
});

it.each([
  ["google.com", "https://google.com"],
  ["www.google.com/maps", "https://www.google.com/maps"],
  ["  example.com/a?b=1  ", "https://example.com/a?b=1"],
  ["https://example.com/x", "https://example.com/x"],
  ["http://example.com/x", "http://example.com/x"],
  ["localhost", "https://localhost"],
  ["localhost:3000/app", "https://localhost:3000/app"],
  ["192.168.1.2", "https://192.168.1.2"],
  ["[::1]:8080", "https://[::1]:8080"],
  ["javascript:alert(1)", "javascript:alert(1)"],
  ["weather", "https://www.google.com/search?q=weather"],
  ["how tall is the eiffel tower", "https://www.google.com/search?q=how+tall+is+the+eiffel+tower"],
  ["what is example.com about", "https://www.google.com/search?q=what+is+example.com+about"],
  ["   ", null],
])("the address bar reads %j as %j", (input, expected) => {
  expect(addressUrl(input)).toBe(expected);
});

it("a typed host goes out with https://, and a refused local address shows a visible note", async () => {
  const browser = vi.fn(async ({ action, url }: Record<string, unknown>) => {
    if (action === "navigate" && String(url).includes("localhost"))
      throw new Error(
        "Error invoking remote method 'hz:browser': Error: Enter a public HTTPS address without credentials.",
      );
    return { status: "ready", url: action === "navigate" ? String(url) : "" };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active={false} onClose={vi.fn()} />);
  const field = screen.getByRole("textbox", { name: "Website address" });
  fireEvent.change(field, { target: { value: "www.google.com/maps" } });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "navigate", url: "https://www.google.com/maps" }));
  fireEvent.change(field, { target: { value: "localhost" } });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/only public https websites work here/);
  fireEvent.change(field, { target: { value: "localhost2" } });
  expect(screen.queryByRole("alert")).toBeNull();
});

const TABS = [
  { id: "t-00000001", owner: "person", selected: true, status: "ready", url: "https://one.example.com/", title: "One" },
  { id: "t-00000002", owner: "person", selected: false, status: "ready", url: "https://two.example.com/", title: "" },
];
function tabBridge(initial = TABS) {
  let tabs = initial.map((tab) => ({ ...tab }));
  const select = (id: string) => {
    tabs = tabs.map((tab) => ({ ...tab, selected: tab.id === id }));
  };
  const browser = vi.fn(async (request: Record<string, unknown>) => {
    if (request.action === "navigate" && tabs.length === 0) {
      tabs = [
        { id: "home", owner: "person", selected: true, status: "ready", url: String(request.url), title: "Home" },
      ];
    }
    if (request.action === "select-tab") select(String(request.tab));
    if (request.action === "close-tab") {
      tabs = tabs.filter((tab) => tab.id !== request.tab);
      if (tabs[0] && !tabs.some((tab) => tab.selected)) select(tabs[0].id);
    }
    if (request.action === "new-tab") {
      tabs = [
        ...tabs.map((tab) => ({ ...tab, selected: false })),
        { id: "t-00000003", owner: "person", selected: true, status: "empty", url: "", title: "" },
      ];
    }
    const current = tabs.find((tab) => tab.selected);
    return { status: current?.status ?? "empty", url: current?.url ?? "", tabs, selected: current?.id ?? null };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  return browser;
}

it("opens one default tab on first activation and restores it without navigating again", async () => {
  const browser = tabBridge([]);
  const close = vi.fn();
  const view = render(<BrowserPanel active={false} onClose={close} />);
  await act(async () => {});
  expect(browser).not.toHaveBeenCalledWith(expect.objectContaining({ action: "navigate" }));
  view.rerender(<BrowserPanel active onClose={close} />);
  expect(await screen.findByRole("tab", { name: "Home" })).toHaveAttribute("aria-selected", "true");
  expect(browser).toHaveBeenCalledWith({ action: "navigate", url: "https://heinzel.team" });
  const plus = screen.getByRole("button", { name: "New tab" });
  expect(plus).toHaveTextContent(/^$/);
  const closePanel = screen.getByRole("button", { name: "Close browser panel" });
  expect(closePanel).toHaveTextContent(/^$/);
  fireEvent.click(closePanel);
  expect(close).toHaveBeenCalledOnce();
  view.rerender(<BrowserPanel active={false} onClose={close} />);
  view.rerender(<BrowserPanel active onClose={close} />);
  await act(async () => {});
  expect(browser.mock.calls.filter(([request]) => request.action === "navigate")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Close tab Home" }));
  await waitFor(() => expect(screen.queryByRole("tab", { name: "Home" })).toBeNull());
  expect(browser.mock.calls.filter(([request]) => request.action === "navigate")).toHaveLength(1);
});

it("does not navigate or overwrite a draft typed before the empty snapshot resolves", async () => {
  let resolve!: (result: { status: string; tabs: never[]; selected: null }) => void;
  const opening = new Promise<{ status: string; tabs: never[]; selected: null }>((done) => {
    resolve = done;
  });
  const browser = vi.fn(async ({ action }: Record<string, unknown>) =>
    action === "tabs" ? opening : { status: "empty" },
  );
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const field = screen.getByRole("textbox", { name: "Website address" });
  fireEvent.change(field, { target: { value: "fast input" } });
  await act(async () => resolve({ status: "empty", tabs: [], selected: null }));
  expect(field).toHaveValue("fast input");
  expect(browser).not.toHaveBeenCalledWith(expect.objectContaining({ action: "navigate" }));
});

it("keeps an explicitly closed last tab closed when the workspace remounts the panel", async () => {
  const browser = tabBridge([]);
  const startup = { current: false };
  const view = render(<BrowserPanel active onClose={vi.fn()} startup={startup} />);
  await screen.findByRole("tab", { name: "Home" });
  fireEvent.click(screen.getByRole("button", { name: "Close tab Home" }));
  await waitFor(() => expect(screen.queryByRole("tab", { name: "Home" })).toBeNull());
  view.unmount();

  render(<BrowserPanel active onClose={vi.fn()} startup={startup} />);
  await act(async () => {});
  expect(screen.queryByRole("tab")).toBeNull();
  expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue("");
  expect(browser.mock.calls.filter(([request]) => request.action === "navigate")).toHaveLength(1);
});

it("shows the tabs the desktop holds when the panel opens again, and switches and closes them", async () => {
  const browser = tabBridge();
  render(<BrowserPanel active onClose={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));
  expect(browser).toHaveBeenCalledWith({ action: "tabs" });
  expect(screen.getByRole("tab", { name: "One" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue("https://one.example.com/");
  fireEvent.click(screen.getByRole("tab", { name: "two.example.com" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "select-tab", tab: "t-00000002" }));
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue("https://two.example.com/"),
  );
  fireEvent.click(screen.getByRole("button", { name: "Close tab two.example.com" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "close-tab", tab: "t-00000002" }));
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(1));
});

it("keeps the remaining tab ready when the closed tab's reload rejects", async () => {
  const [first, second] = TABS;
  if (!first || !second) {
    throw new Error("The reload fixture requires two tabs");
  }
  let rejectReload!: (error: Error) => void;
  let tabs = TABS;
  let selected = first;
  let revision = 1;
  const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
    if (action === "reload") {
      return await new Promise<never>((_resolve, reject) => {
        rejectReload = reject;
      });
    }
    if (action === "close-tab") {
      selected = { ...second, selected: true };
      tabs = [selected];
      revision += 1;
    }
    return { status: selected.status, url: selected.url, selected: selected.id, tabs, revision };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const reload = await screen.findByRole("button", { name: "Reload the website" });
  await waitFor(() => expect(reload).toBeEnabled());
  fireEvent.click(reload);
  expect(browser).toHaveBeenCalledWith({ action: "reload" });
  fireEvent.click(screen.getByRole("button", { name: "Close tab One" }));
  expect(browser).toHaveBeenCalledWith({ action: "close-tab", tab: first.id });
  await waitFor(() =>
    expect(screen.getByRole("tab", { name: "two.example.com" })).toHaveAttribute("aria-selected", "true"),
  );
  await act(async () => rejectReload(new Error("closed tab's reload refused")));
  expect(screen.getAllByRole("tab")).toHaveLength(1);
  expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue(second.url);
  expect(screen.getByRole("button", { name: "Reload the website" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /Refresh failed/ })).not.toBeInTheDocument();
});

it("a new tab opens from the plus button and from Ctrl-T; Ctrl-W closes the selected tab", async () => {
  const browser = tabBridge();
  render(<BrowserPanel active onClose={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));
  fireEvent.click(screen.getByRole("button", { name: "New tab" }));
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(3));
  await waitFor(() => expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue(""));
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Website address" }), { key: "w", ctrlKey: true });
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "close-tab", tab: "t-00000003" }));
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Website address" }), { key: "t", ctrlKey: true });
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(3));
});

it("a delayed new-tab response clears the address restored while that request was pending", async () => {
  vi.useFakeTimers();
  try {
    const browser = tabBridge();
    const read = browser.getMockImplementation();
    if (!read) throw new Error("The fixture must supply a browser bridge");
    let restore = () => {};
    let open = () => {};
    const restored = new Promise<void>((resolve) => {
      restore = resolve;
    });
    const opened = new Promise<void>((resolve) => {
      open = resolve;
    });
    browser.mockImplementation(async (request) => {
      // A state poll can display the existing tabs before the opening tabs request returns.
      if (request.action === "tabs") {
        const snapshot = await read(request);
        await restored;
        return snapshot;
      }
      if (request.action === "new-tab") await opened;
      return read(request);
    });
    render(<BrowserPanel active onClose={vi.fn()} />);
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(screen.getAllByRole("tab")).toHaveLength(2);
    const field = screen.getByRole("textbox", { name: "Website address" });
    fireEvent.click(screen.getByRole("button", { name: "New tab" }));
    await act(async () => restore());
    await act(async () => open());
    expect(screen.getAllByRole("tab")).toHaveLength(3);
    expect(screen.getByRole("tab", { name: "New tab" })).toHaveAttribute("aria-selected", "true");
    expect(field).toHaveValue("");
    // A poll of the same selected tab must still leave an address being typed alone.
    fireEvent.change(field, { target: { value: "example.com/draft" } });
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(field).toHaveValue("example.com/draft");
  } finally {
    vi.useRealTimers();
  }
});

it("the Mac menu's New Tab and Close Tab are taken by the panel, and Close Tab is left alone with no tab", async () => {
  const browser = tabBridge();
  render(<BrowserPanel active onClose={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));
  const ask = (detail: string) => {
    const event = new CustomEvent("hz:menu", { detail, cancelable: true });
    return !window.dispatchEvent(event);
  };
  expect(ask("new-tab")).toBe(true);
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(3));
  expect(ask("close-tab")).toBe(true);
  expect(ask("search")).toBe(false);
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "close-tab", tab: "t-00000003" }));
});

it("Ctrl-T and Ctrl-W outside the panel, with Cmd, or on macOS are left to their owners", async () => {
  const browser = tabBridge();
  render(<BrowserPanel active onClose={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));
  fireEvent.keyDown(document.body, { key: "t", ctrlKey: true });
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Website address" }), { key: "t", metaKey: true });
  const platform = vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Website address" }), { key: "w", ctrlKey: true });
  platform.mockRestore();
  expect(browser).not.toHaveBeenCalledWith({ action: "new-tab" });
  expect(browser).not.toHaveBeenCalledWith(expect.objectContaining({ action: "close-tab" }));
});

it("the shortcuts do nothing while another panel is in front", async () => {
  const browser = tabBridge();
  render(<BrowserPanel active={false} onClose={vi.fn()} />);
  fireEvent.keyDown(document, { key: "t", ctrlKey: true });
  expect(browser).not.toHaveBeenCalledWith({ action: "new-tab" });
});

it("a link the desktop could not open shows a note, offers Open in browser when allowed, and can be dismissed", async () => {
  let link: { url: string; reason: string; external: boolean } | null = {
    url: "https://late.example.com/",
    reason: "limit",
    external: true,
  };
  const browser = vi.fn(async ({ action }: Record<string, unknown>) => {
    if (action === "link-external" || action === "link-dismiss") link = null;
    return { status: "empty", tabs: [], selected: null, link };
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(await screen.findByText(/All 8 tabs are in use/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Open this link in your browser" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "link-external" }));
  await waitFor(() => expect(screen.queryByText(/All 8 tabs are in use/)).toBeNull());
});

it("a refused link without an external way out has only Dismiss", async () => {
  const browser = vi.fn(async () => ({
    status: "empty",
    tabs: [],
    selected: null,
    link: { url: "https://localhost/", reason: "refused", external: false },
  }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(await screen.findByText(/public HTTPS websites only/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Open this link in your browser" })).toBeNull();
  expect(screen.getByRole("button", { name: "Dismiss" })).toBeVisible();
});

it("an agent's tab shows the agent's name and does not use up the person's tabs", async () => {
  const person = Array.from({ length: 7 }, (_, index) => ({
    id: `t-0000001${index}`,
    owner: "person",
    selected: index === 0,
    status: "ready",
    url: `https://p${index}.example.com/`,
    title: `Page ${index}`,
  }));
  const agent = {
    id: "t-000000aa",
    owner: "agent:chat-1",
    agent: { name: "Ada", kind: "heinzel" },
    selected: false,
    status: "ready",
    url: "https://shop.example.com/",
    title: "Shop",
  };
  const browser = vi.fn(async () => ({
    status: "ready",
    url: "https://p0.example.com/",
    tabs: [...person, agent],
    selected: "t-00000010",
  }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(8));
  expect(screen.getByRole("tab", { name: "Ada: Shop" })).toHaveAttribute("aria-selected", "false");
  expect(screen.getByRole("button", { name: "New tab" })).toBeEnabled();
});

function agentBridge(kind = "heinzel", name = "Ada") {
  const tab = {
    id: "t-000000aa",
    owner: `agent:${name}`,
    agent: { name, kind },
    selected: true,
    status: "ready",
    url: "https://shop.example.com/",
    title: "Shop",
    paused: false,
    commit: null as { summary: string; id: string } | null,
  };
  const mine = {
    id: "t-00000001",
    owner: "person",
    selected: false,
    status: "ready",
    url: "https://mine.example.com/",
    title: "Mine",
  };
  let stopped = false;
  const state = () => ({
    status: "ready",
    url: tab.url,
    tabs: stopped ? [{ ...mine, selected: true }] : [mine, { ...tab }],
    selected: stopped ? mine.id : tab.id,
  });
  const browser = vi.fn(async (request: Record<string, unknown>) => {
    if (request.action === "take-over") tab.paused = true;
    if (request.action === "hand-back") tab.paused = false;
    if (request.action === "stop-agent") stopped = true;
    if (request.action === "commit-approve" || request.action === "commit-refuse") tab.commit = null;
    return state();
  });
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  return { browser, tab };
}
const sent = (browser: ReturnType<typeof vi.fn>, action: string) =>
  browser.mock.calls
    .map(([request]) => request as Record<string, unknown>)
    .filter((request) => request.action === action);

it("an agent tab has a bar with Take over, Hand back and Stop, each for that tab only", async () => {
  const { browser, tab } = agentBridge();
  render(<BrowserPanel active onClose={vi.fn()} />);
  const bar = await screen.findByRole("group", { name: "Ada is using this tab" });
  expect(bar).toHaveTextContent("Ada is using this tab");
  expect(screen.queryByRole("button", { name: "Hand back" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Take over" }));
  expect(sent(browser, "take-over")).toEqual([{ action: "take-over", tab: tab.id }]);
  expect(await screen.findByText("You took over this tab. Ada waits until you hand it back.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Take over" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Hand back" }));
  expect(sent(browser, "hand-back")).toEqual([{ action: "hand-back", tab: tab.id }]);
  await screen.findByRole("button", { name: "Take over" });
  fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  expect(sent(browser, "stop-agent")).toEqual([{ action: "stop-agent", tab: tab.id }]);
  // The agent's tabs are gone, and so is the bar.
  await waitFor(() => expect(screen.queryByRole("group", { name: /is using this tab/ })).toBeNull());
  expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
});

it("a tab the person took over by typing or clicking in the page shows Hand back without a click on Take over", async () => {
  const { tab } = agentBridge();
  tab.paused = true;
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "Hand back" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Take over" })).toBeNull();
});

it("a Heinzel's tab shows the Heinzel's face and name, an outside agent's tab its name and an agent mark", async () => {
  agentBridge();
  const first = render(<BrowserPanel active onClose={vi.fn()} />);
  const heinzel = await screen.findByRole("tab", { name: "Ada: Shop" });
  expect(heinzel.querySelector("[data-agent-kind]")).toHaveAttribute("data-agent-kind", "heinzel");
  // The person's own tab carries no agent mark, and no bar when it is the one shown.
  expect(screen.getByRole("tab", { name: "Mine" }).querySelector("[data-agent-kind]")).toBeNull();
  first.unmount();
  agentBridge("external", "ci-bot");
  render(<BrowserPanel active onClose={vi.fn()} />);
  const outside = await screen.findByRole("tab", { name: "ci-bot: Shop" });
  expect(outside.querySelector("[data-agent-kind]")).toHaveAttribute("data-agent-kind", "external");
  expect(screen.getByRole("group", { name: "ci-bot is using this tab" })).toBeVisible();
});

it("the person's own tab has no agent bar and no commit card", async () => {
  const browser = vi.fn(async () => ({
    status: "ready",
    url: "https://mine.example.com/",
    selected: "t-00000001",
    tabs: [
      {
        id: "t-00000001",
        owner: "person",
        selected: true,
        status: "ready",
        url: "https://mine.example.com/",
        title: "Mine",
      },
      {
        id: "t-000000aa",
        owner: "agent:ci-bot",
        agent: { name: "ci-bot", kind: "external" },
        selected: false,
        status: "ready",
        url: "https://shop.example.com/",
        title: "Shop",
        commit: { summary: 'Click button "Buy now" on shop.example.com (browser tab t-000000aa)', id: "c".repeat(16) },
      },
    ],
  }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  // The waiting tab says so in the strip; its card shows only once the person looks at that tab.
  expect(await screen.findByRole("tab", { name: /^ci-bot: Shop\s*, waiting for your answer$/ })).toBeVisible();
  expect(screen.queryByRole("region", { name: /asks for your yes/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Take over" })).toBeNull();
});

it.each([
  ["Approve", "commit-approve"],
  ["Decline", "commit-refuse"],
])(
  "the commit card shows the action and its target unchanged, and %s sends %s for that tab",
  async (button, action) => {
    const { browser, tab } = agentBridge("external", "ci-bot");
    const summary = 'Click button "Buy now" on shop.example.com (browser tab t-000000aa)';
    tab.commit = { summary, id: "a".repeat(16) };
    render(<BrowserPanel active onClose={vi.fn()} />);
    const card = await screen.findByRole("region", { name: "ci-bot asks for your yes:" });
    expect(card).toHaveAccessibleDescription(summary);
    // Not a dialog or any other overlay the panel hides the page for: the page the person is asked about stays.
    expect(
      card.closest(
        '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], [role="tooltip"], dialog, .viewport-popover, [popover]',
      ),
    ).toBeNull();
    expect(sent(browser, "commit-approve")).toEqual([]);
    expect(sent(browser, "commit-refuse")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: button }));
    expect(sent(browser, action)).toEqual([{ action, tab: tab.id, commit: "a".repeat(16) }]);
    expect(sent(browser, action === "commit-approve" ? "commit-refuse" : "commit-approve")).toEqual([]);
    await waitFor(() => expect(screen.queryByRole("region", { name: /asks for your yes/ })).toBeNull());
  },
);

it("in the PWA there are no agent tabs, no bar and no commit card", () => {
  Object.defineProperty(window, "heinzelDesktop", { value: undefined, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(screen.queryByRole("tablist")).toBeNull();
  for (const name of ["Take over", "Hand back", "Stop", "Approve", "Decline"])
    expect(screen.queryByRole("button", { name })).toBeNull();
});

it("does not show the settings help in the browser panel", () => {
  const sentence = /Some websites forbid automated use of an account/;
  Object.defineProperty(window, "heinzelDesktop", {
    value: { browser: vi.fn(async () => ({ status: "empty" })) },
    configurable: true,
  });
  const desktop = render(<BrowserPanel active onClose={vi.fn()} />);
  expect(screen.queryByText(sentence)).toBeNull();
  desktop.unmount();
  Reflect.deleteProperty(window, "heinzelDesktop");
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(screen.queryByText(sentence)).toBeNull();
});

it.each([
  ["Approve", "commit-approve"],
  ["Decline", "commit-refuse"],
])(
  "%s on a card that is no longer the tab's card, or clicked twice, never answers the next card",
  async (button, action) => {
    // The desktop as it is: an answer counts only for the card it names; then the agent's next card is there at once.
    const cardA = { summary: 'Click button "More" on shop.example.com', id: "a".repeat(16) };
    const cardB = { summary: 'Click button "Pay 900" on shop.example.com', id: "b".repeat(16) };
    let current: typeof cardA | null = cardA;
    const answered: string[] = [];
    const state = () => ({
      status: "ready",
      url: "https://shop.example.com/",
      selected: "t-000000aa",
      tabs: [
        {
          id: "t-000000aa",
          owner: "agent:ci-bot",
          agent: { name: "ci-bot", kind: "external" },
          selected: true,
          status: "ready",
          url: "https://shop.example.com/",
          title: "Shop",
          commit: current,
        },
      ],
    });
    let hold: Promise<void> | null = null;
    const browser = vi.fn(async (request: Record<string, unknown>) => {
      if (request.action === "commit-approve" || request.action === "commit-refuse") {
        if (request.commit !== current?.id) throw new Error("Unknown tab.");
        answered.push(`${request.action}:${request.commit}`);
        current = cardB;
        // The panel does not hear of card B yet: its answer is still on the way.
        if (hold) await hold;
      }
      return state();
    });
    Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
    render(<BrowserPanel active onClose={vi.fn()} />);
    const card = await screen.findByRole("region", { name: "ci-bot asks for your yes:" });
    expect(card).toHaveAccessibleDescription(cardA.summary);
    let release = () => {};
    hold = new Promise((resolve) => {
      release = resolve;
    });
    // A double click on the card the person read: both clicks name card A.
    fireEvent.click(screen.getByRole("button", { name: button }));
    fireEvent.click(screen.getByRole("button", { name: button }));
    release();
    await waitFor(() => expect(sent(browser, action)).toHaveLength(2));
    expect(sent(browser, action).map((request) => request.commit)).toEqual([cardA.id, cardA.id]);
    expect(answered).toEqual([`${action}:${cardA.id}`]);
    // Card B is still waiting, unanswered, and it is what the panel shows next.
    expect(current).toBe(cardB);
    await waitFor(() =>
      expect(screen.getByRole("region", { name: /asks for your yes/ })).toHaveAccessibleDescription(cardB.summary),
    );
    // Now the person reads B: only this click names B.
    hold = null;
    fireEvent.click(screen.getByRole("button", { name: button }));
    await waitFor(() => expect(answered).toEqual([`${action}:${cardA.id}`, `${action}:${cardB.id}`]));
  },
);

it("shows the page's icon beside the address, and none while another address is typed", async () => {
  const icon = "data:image/png;base64,iVBORw0KGgo=";
  const tab = { id: "t-00000001", owner: "person", selected: true, status: "ready", title: "Page" };
  const browser = vi.fn(async () => ({
    status: "ready",
    url: "https://icons.example.com/",
    tabs: [{ ...tab, url: "https://icons.example.com/", favicon: icon }],
    selected: tab.id,
  }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  const address = await screen.findByRole("textbox", { name: "Website address" });
  await waitFor(() => expect(address).toHaveValue("https://icons.example.com/"));
  const beside = () => address.parentElement?.querySelector(':scope > img[data-favicon="image"]');
  expect(beside()).toHaveAttribute("src", icon);
  fireEvent.change(address, { target: { value: "other.example.com" } });
  expect(beside()).toBeNull();
});

it("a page that cannot open here offers Open in the default browser next to the message", async () => {
  const browser = vi.fn(async () => ({ status: "unavailable", url: "https://assets.example.com/file.pdf" }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  fireEvent.change(screen.getByRole("textbox", { name: "Website address" }), {
    target: { value: "https://assets.example.com/file.pdf#page=3" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Open this address" }));
  const message = await screen.findByText("This site could not open here");
  const fallback = message.parentElement?.querySelector("[data-heinzel-browser-fallback]");
  expect(fallback).not.toBeNull();
  fireEvent.click(fallback as Element);
  expect(browser).toHaveBeenCalledWith({ action: "external" });
});

it("no fallback action while a page is loading or ready", async () => {
  const browser = vi.fn(async () => ({ status: "ready", url: "https://example.com/" }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  const { container } = render(<BrowserPanel active onClose={vi.fn()} />);
  await screen.findByRole("button", { name: "Reload the website" });
  expect(container.querySelector("[data-heinzel-browser-fallback]")).toBeNull();
});

it("a popup the page opened shows up by the poll with its address, and the opener returns when it closes itself", async () => {
  vi.useFakeTimers();
  try {
    const tab = (id: string, url: string, title: string, selected: boolean) => ({
      id,
      owner: "person",
      selected,
      status: "ready",
      url,
      title,
      favicon: null,
      agent: null,
      paused: false,
      commit: null,
    });
    const opener = (selected: boolean) => tab("t-00000001", "https://news.example.com/", "News", selected);
    const popup = tab("t-00000002", "https://accounts.google.com/gsi/select", "Sign in", true);
    let snapshot = {
      tabs: [opener(true)],
      selected: "t-00000001",
      url: "https://news.example.com/",
      status: "ready",
      revision: 1,
    };
    const browser = vi.fn(async () => snapshot);
    Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
    render(<BrowserPanel active onClose={vi.fn()} />);
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(screen.getAllByRole("tab")).toHaveLength(1);
    // The desktop opened the popup from the page (no request from the panel): the next poll shows and selects it.
    snapshot = { tabs: [opener(false), popup], selected: popup.id, url: popup.url, status: "ready", revision: 2 };
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(screen.getAllByRole("tab")).toHaveLength(2);
    expect(screen.getByRole("tab", { name: "Sign in" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue(popup.url);
    // window.close() in the popup: the desktop drops it and selects the opener again.
    snapshot = {
      tabs: [opener(true)],
      selected: "t-00000001",
      url: "https://news.example.com/",
      status: "ready",
      revision: 3,
    };
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(screen.getAllByRole("tab")).toHaveLength(1);
    expect(screen.getByRole("tab", { name: "News" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("textbox", { name: "Website address" })).toHaveValue("https://news.example.com/");
  } finally {
    vi.useRealTimers();
  }
});

it("downloads show as rows: progress with Cancel, done with Show in Finder, failed with its reason", async () => {
  const downloads = [
    { id: "d1", name: "big.zip", state: "progressing", received: 1024, total: 2048 },
    { id: "d2", name: "paper.pdf", state: "completed", received: 10, total: 10 },
    { id: "d3", name: "tool.pkg", state: "completed", received: 10, total: 10, risky: true },
    { id: "d4", name: "lost.bin", state: "failed", reason: "interrupted", received: 0, total: 0 },
  ];
  const browser = vi.fn(async () => ({ status: "empty", tabs: [], selected: null, downloads }));
  Object.defineProperty(window, "heinzelDesktop", { value: { browser }, configurable: true });
  render(<BrowserPanel active onClose={vi.fn()} />);
  expect(await screen.findByText("big.zip")).toBeVisible();
  expect(screen.getByText("1 KB of 2 KB")).toBeVisible();
  expect(screen.getByText(/connection was interrupted/)).toBeVisible();
  expect(screen.getByText(/never opens it/)).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "download-cancel", download: "d1" }));
  fireEvent.click(screen.getAllByRole("button", { name: "Show in Finder" })[0] as HTMLElement);
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "download-show", download: "d2" }));
  fireEvent.click(screen.getByRole("button", { name: "Dismiss lost.bin" }));
  await waitFor(() => expect(browser).toHaveBeenCalledWith({ action: "download-dismiss", download: "d4" }));
});
