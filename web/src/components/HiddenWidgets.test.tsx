import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { mockApi } from "@/test/render";
import { HiddenWidgets, HideToast, useWidgetVisibility } from "./HiddenWidgets";

const hidden = [
  { id: "weather.card", title: "Weather", module: "weather" },
  { id: "mail.card", title: "Mail", module: "mail" },
];

describe("The list of hidden widgets", () => {
  it("is not there while nothing is hidden", () => {
    const { container } = render(<HiddenWidgets hidden={[]} restore={async () => {}} restoreAll={async () => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("counts what is hidden and opens a list with a Restore per widget", async () => {
    const user = userEvent.setup();
    render(<HiddenWidgets hidden={hidden} restore={async () => {}} restoreAll={async () => {}} />);
    await user.click(screen.getByRole("button", { name: "Hidden widgets (2)" }));
    const dialog = screen.getByRole("dialog", { name: "Hidden widgets" });
    expect(dialog).toHaveTextContent("Weather");
    expect(dialog).toHaveTextContent("mail");
    // What hiding means, in the place a person looks for the way back.
    expect(dialog).toHaveTextContent("Hiding only removes the card; its Heinzel keeps working.");
    expect(screen.getByRole("button", { name: "Restore Weather" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Restore Mail" })).toBeInTheDocument();
  });

  it("restores one widget or all of them", async () => {
    const user = userEvent.setup();
    const restore = vi.fn(async () => {});
    const restoreAll = vi.fn(async () => {});
    render(<HiddenWidgets hidden={hidden} restore={restore} restoreAll={restoreAll} />);
    await user.click(screen.getByRole("button", { name: "Hidden widgets (2)" }));
    await user.click(screen.getByRole("button", { name: "Restore Mail" }));
    expect(restore).toHaveBeenLastCalledWith(["mail.card"]);
    await user.click(screen.getByRole("button", { name: "Restore all" }));
    expect(restoreAll).toHaveBeenCalledTimes(1);
    expect(restore).toHaveBeenCalledTimes(1);
  });

  it("closes on Escape and when the person presses outside it", async () => {
    const user = userEvent.setup();
    render(
      <div>
        <button type="button">outside</button>
        <HiddenWidgets hidden={hidden} restore={async () => {}} restoreAll={async () => {}} />
      </div>,
    );
    const trigger = screen.getByRole("button", { name: "Hidden widgets (2)" });
    await user.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "outside" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("closes by itself once the last widget is restored", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <HiddenWidgets hidden={hidden.slice(0, 1)} restore={async () => {}} restoreAll={async () => {}} />,
    );
    await user.click(screen.getByRole("button", { name: "Hidden widgets (1)" }));
    rerender(<HiddenWidgets hidden={[]} restore={async () => {}} restoreAll={async () => {}} />);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("keeps the focus on the page when restoring the last widget removes its button", async () => {
    const user = userEvent.setup();
    const none = { restore: async () => {}, restoreAll: async () => {} };
    const page = (items: typeof hidden) => (
      <>
        <main id="content" tabIndex={-1} />
        <HiddenWidgets hidden={items} {...none} />
      </>
    );
    const { rerender } = render(page(hidden.slice(0, 1)));
    await user.click(screen.getByRole("button", { name: "Hidden widgets (1)" }));
    await user.click(screen.getByRole("button", { name: /Restore Weather/ }));
    rerender(page([]));
    await waitFor(() => expect(document.getElementById("content")).toHaveFocus());
  });
});

describe("The toast after hiding a widget", () => {
  it("offers Undo and goes by itself after eight seconds", () => {
    vi.useFakeTimers();
    try {
      const onUndo = vi.fn();
      const onDone = vi.fn();
      render(<HideToast onUndo={onUndo} onDone={onDone} />);
      expect(screen.getByRole("status")).toHaveTextContent("Hidden.");
      screen.getByRole("button", { name: "Undo" }).click();
      expect(onUndo).toHaveBeenCalledTimes(1);
      vi.advanceTimersByTime(7999);
      expect(onDone).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(onDone).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("Widget visibility", () => {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      {children}
    </QueryClientProvider>
  );
  const item = (id: string, kind: string, today: boolean, byDefault: boolean) => ({
    id,
    kind,
    title: id,
    module: "m",
    slots: { today },
    defaults: { today: byDefault },
  });

  it("lists only widgets that are on by default and off now", async () => {
    mockApi({
      "/api/system/ui/list": [
        item("hidden", "widget", false, true),
        item("shown", "widget", true, true),
        item("off-by-default", "widget", false, false),
        item("not-a-widget", "page", false, true),
      ],
    });
    const { result } = renderHook(() => useWidgetVisibility(), { wrapper });
    await waitFor(() => expect(result.current.hidden.map((w) => w.id)).toEqual(["hidden"]));
  });

  it("names a hidden widget as its card did, and by its listing title when the card has no value", async () => {
    mockApi({
      "/api/system/ui/list": [item("acme:at-work", "widget", false, true), item("acme:roadmap", "widget", false, true)],
      "/api/system/ui/widgets": [
        { id: "acme:at-work", widget: { kind: "metric", label: "Zones at work now", value: "2/3" } },
        { id: "acme:roadmap", widget: null },
      ],
    });
    const { result } = renderHook(() => useWidgetVisibility(), { wrapper });
    await waitFor(() =>
      expect(result.current.hidden.map((w) => w.title)).toEqual(["Zones at work now", "acme:roadmap"]),
    );
  });

  it("restores widgets one call at a time, in order, on the Today slot", async () => {
    const { calls } = mockApi({
      "/api/system/ui/list": [],
      "/api/system/ui/show": {},
      "/api/system/ui/hide": {},
    });
    const { result } = renderHook(() => useWidgetVisibility(), { wrapper });
    await result.current.restore(["a", "b"]);
    await result.current.hide("c");
    const writes = calls
      .filter((request) => request.method === "POST")
      .map((request) => {
        const url = new URL(request.url);
        return `${url.pathname.split("/").pop()} ${url.searchParams.get("item")} ${url.searchParams.get("slot")}`;
      });
    expect(writes).toEqual(["show a today", "show b today", "hide c today"]);
  });

  it("lists a merged card once under its new id and sends a retired id's call to it", async () => {
    const { calls } = mockApi({
      "/api/system/ui/list": [
        { ...item("weather:weather-today", "widget", false, true), replaces: ["weather:forecast-today"] },
        item("weather:forecast-today", "widget", false, true), // an older listing that still names the retired id
      ],
      "/api/system/ui/show": {},
    });
    const { result } = renderHook(() => useWidgetVisibility(), { wrapper });
    await waitFor(() => expect(result.current.hidden.map((w) => w.id)).toEqual(["weather:weather-today"]));
    await result.current.restore(["weather:forecast-today", "weather:weather-today"]);
    const writes = calls
      .filter((request) => request.method === "POST")
      .map((request) => new URL(request.url).searchParams.get("item"));
    expect(writes).toEqual(["weather:weather-today"]);
  });

  it("restores all of them in one call on the Today slot", async () => {
    const { calls } = mockApi({ "/api/system/ui/list": [], "/api/system/ui/restore": [] });
    const { result } = renderHook(() => useWidgetVisibility(), { wrapper });
    await result.current.restoreAll();
    const writes = calls
      .filter((request) => request.method === "POST")
      .map((request) => {
        const url = new URL(request.url);
        return `${url.pathname} ${url.searchParams.get("slot")}`;
      });
    expect(writes).toEqual(["/api/system/ui/restore today"]);
  });
});
