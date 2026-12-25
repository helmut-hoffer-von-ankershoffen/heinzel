import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { type ReactNode, useState } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { WorkspacePanels } from "@/layout/WorkspacePanels";
import { viewSDK } from "@/plugins/Views";
import { expectPaneStructure } from "@/test/pane";
import { expectAccessible, mockApi } from "@/test/render";
import { type About, AboutNumbers, aboutText, OPEN_AFTER } from "./AboutNumbers";
import { StatusItems, TodayWidgets } from "./Contributions";
import { assertActionStructure } from "./PaneActions";

const shop: About = {
  where: "The shop's own order list, read through its API.",
  what: "Every paid order since midnight, refunds left out.",
  how: "The sum of the orders, each at the rate of its day.",
  missing: "Orders of the last ten minutes may not be there yet.",
  read_at: "2026-03-05T09:30:00",
};
const SIGN = { name: "About these numbers" };
const entry = { module: "shop", plugin: "heinzel-shop", order: 500, refresh: 60, problem: null };

/** One card (or footer item) as the server sends it, in the app's own frame. */
const today = (widget: object | null, more: object = {}) =>
  mockApi({
    "/api/system/ui/widgets": [{ ...entry, id: "shop:orders", slots: { today: true }, widget, ...more }],
  });
const mount = (element: ReactNode) =>
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>{element}</MemoryRouter>
    </Providers>,
  );
const Cards = ({ ask }: { ask?: (text: string) => void }) => (
  <ul>
    <TodayWidgets ask={ask && { name: "Helmi", ask }} />
  </ul>
);
const phone = (narrow: boolean) =>
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: narrow && query.includes("max-width: 639px"),
    addEventListener: () => {},
    removeEventListener: () => {},
  }));

beforeEach(() => sessionStorage.setItem("hz.token", "test-token"));
afterEach(() => vi.unstubAllGlobals());

const KINDS: Record<string, object> = {
  card: { kind: "card", title: "Orders", tone: "neutral", body: "Twelve." },
  text: { kind: "text", title: "Orders", text: "Twelve orders." },
  list: { kind: "list", title: "Orders", items: [{ text: "Twelve", tone: "neutral" }] },
  metric: { kind: "metric", label: "Orders", value: "12", tone: "neutral" },
  progress: { kind: "progress", label: "Orders", done: 1, total: 2 },
  graphic: { kind: "graphic", label: "Orders", value: "12", tone: "neutral" },
  "graphic with a picture": { kind: "graphic", label: "Orders", value: "12", tone: "neutral", icon: "globe" },
  chart: {
    kind: "chart",
    title: "Orders",
    summary: "Rises to 12",
    tone: "neutral",
    series: [
      { at: "a", value: 1 },
      { at: "b", value: 12 },
    ],
  },
  "heat strips": {
    kind: "chart",
    title: "Orders",
    summary: "Busy at noon",
    tone: "neutral",
    series: [
      { at: "a", value: 1 },
      { at: "b", value: 12 },
    ],
    strips: [{ label: "Shop", values: [0.2, 0.9] }],
  },
};

describe("the sign on a card", () => {
  it.each(Object.keys(KINDS))("stands right after the title of a %s and opens its lines", async (kind) => {
    today({ ...KINDS[kind], about: shop }, { detail: { kind: "navigate", path: "/settings" } });
    const user = userEvent.setup();
    mount(<Cards />);
    const heading = await screen.findByRole("heading", { name: "Orders" });
    const card = heading.closest("li") as HTMLElement;
    const sign = within(card).getByRole("button", SIGN);
    const order = [...card.querySelectorAll("h3, button")];
    expect(order[order.indexOf(heading) + 1]).toBe(sign);
    assertActionStructure(card);
    await user.click(sign);
    const lines = screen.getByRole("dialog", SIGN);
    expect(lines).toHaveFocus();
    expect(
      within(lines)
        .getAllByRole("term")
        .map((term) => term.textContent),
    ).toEqual(["Where from", "What is counted", "How it was worked out", "What is missing", "Last read"]);
    expect(
      within(lines)
        .getAllByRole("definition")
        .map((line) => line.textContent),
    ).toEqual([shop.where, shop.what, shop.how, shop.missing, "Thu 5 Mar, 09:30"]);
    await expectAccessible(document.body);
  });

  it.each(Object.keys(KINDS))("is not there when a %s says nothing about its numbers", async (kind) => {
    today({ ...KINDS[kind], about: null });
    const { container } = mount(<Cards />);
    await screen.findByRole("heading", { name: "Orders" });
    expect(screen.queryByRole("button", SIGN)).toBeNull();
    expect(container.querySelector("[data-about]")).toBeNull();
  });

  it("reads with the lines when the person asks their Heinzel about the card", async () => {
    today({ ...KINDS.metric, about: { where: shop.where, missing: shop.missing } });
    const ask = vi.fn();
    const user = userEvent.setup();
    mount(<Cards ask={ask} />);
    await user.click(await screen.findByRole("button", { name: "Ask Helmi" }));
    expect(ask).toHaveBeenCalledWith(
      `On my Today page the card “Orders” says: 12\nWhere from: ${shop.where}\nWhat is missing: ${shop.missing}`,
    );
  });

  it("is each view's own, and an arrow key in the lines turns no view", async () => {
    const view = (id: string, about: About | null) => ({
      id,
      label: id,
      widget: { ...KINDS.metric, label: `Orders ${id}`, about },
    });
    const views = [view("today", { what: "Since midnight." }), view("week", { what: "Since Monday." })];
    today(views[0]?.widget ?? null, { views, selected: null });
    const user = userEvent.setup();
    mount(<Cards />);
    await user.click(await screen.findByRole("button", SIGN)); // the one of the view showing; the other is inert
    expect(screen.getByRole("dialog", SIGN)).toHaveTextContent("Since midnight.");
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "today" })).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Escape}");
    await user.click(screen.getByRole("tab", { name: "week" }));
    await user.click(screen.getByRole("button", SIGN));
    expect(screen.getByRole("dialog", SIGN)).toHaveTextContent("Since Monday.");
  });
});

describe("opening and closing", () => {
  const alone = () =>
    render(
      <>
        <AboutNumbers about={shop} />
        <button type="button">Beside</button>
      </>,
    );

  it("closes on Escape and leads back to the sign", async () => {
    const user = userEvent.setup();
    alone();
    screen.getByRole("button", SIGN).focus();
    await user.keyboard("{Enter}");
    expect(screen.getByRole("dialog", SIGN)).toHaveFocus();
    expect(screen.getByRole("button", SIGN)).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", SIGN)).toHaveFocus();
  });

  it("closes on a press beside it or on the sign, and not on one in the lines", async () => {
    const user = userEvent.setup();
    alone();
    await user.click(screen.getByRole("button", SIGN));
    await user.click(screen.getByText(shop.what as string));
    expect(screen.getByRole("dialog", SIGN)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Beside" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", SIGN));
    await user.click(screen.getByRole("button", SIGN));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("lets Tab go on from the sign", async () => {
    const user = userEvent.setup();
    alone();
    await user.click(screen.getByRole("button", SIGN));
    await user.tab();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Beside" })).toHaveFocus();
  });

  it("shows on a resting mouse without taking the focus, and not on one that crosses it or on a finger", () => {
    vi.useFakeTimers();
    try {
      alone();
      const sign = screen.getByRole("button", SIGN);
      const wait = (ms: number) => act(() => vi.advanceTimersByTime(ms));
      fireEvent.pointerEnter(sign, { pointerType: "touch" });
      wait(OPEN_AFTER * 2);
      expect(screen.queryByRole("dialog")).toBeNull();
      fireEvent.pointerEnter(sign, { pointerType: "mouse" });
      wait(OPEN_AFTER / 2);
      fireEvent.pointerLeave(sign, { pointerType: "mouse" });
      wait(OPEN_AFTER * 2);
      expect(screen.queryByRole("dialog")).toBeNull();
      fireEvent.pointerEnter(sign, { pointerType: "mouse" });
      wait(OPEN_AFTER);
      const lines = screen.getByRole("dialog", SIGN);
      expect(lines).not.toHaveFocus();
      fireEvent.pointerLeave(sign, { pointerType: "mouse" });
      fireEvent.pointerEnter(lines, { pointerType: "mouse" }); // across the gap into the lines
      wait(OPEN_AFTER * 2);
      expect(lines).toBeInTheDocument();
      fireEvent.pointerLeave(lines, { pointerType: "mouse" });
      wait(OPEN_AFTER * 2);
      expect(screen.queryByRole("dialog")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("is a sheet with its title and a way to close it on a phone", async () => {
    phone(true);
    const user = userEvent.setup();
    alone();
    await user.click(screen.getByRole("button", SIGN));
    const sheet = screen.getByRole("dialog", SIGN);
    expect(sheet).toHaveAttribute("aria-modal", "true");
    expect(sheet).toHaveTextContent(shop.how as string);
    await user.click(within(sheet).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(screen.getByRole("button", SIGN));
    fireEvent.mouseDown(screen.getByRole("dialog", SIGN)); // the dark around the sheet
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says today's reading as a time, says only what there is, and nothing for a moment it can't read", () => {
    const now = new Date();
    now.setHours(8, 5, 0, 0);
    expect(aboutText({ read_at: now.toISOString() })).toBe("\nLast read: 08:05");
    expect(aboutText({ how: "Added up.", read_at: "soon" })).toBe("\nHow it was worked out: Added up.");
    expect(aboutText(null)).toBe("");
    const { container } = render(<AboutNumbers about={{ read_at: "soon" }} />);
    expect(container).toBeEmptyDOMElement();
  });
});

const panel = (id: string, about: About | null) => ({ id, title: id, content: <p>{id} here</p>, about });
function Panels({ all }: { all: ReturnType<typeof panel>[] }) {
  const [active, setActive] = useState(all[0]?.id ?? "");
  return <WorkspacePanels panels={all} active={active} onSelect={setActive} />;
}

describe("panes and pages", () => {
  it("stands beside the title of a footer pane, which stays open under the lines", async () => {
    mockApi({
      "/api/system/ui/status": [
        {
          ...entry,
          id: "shop:orders",
          slots: { footer: true },
          item: {
            text: "12 orders",
            tone: "ok",
            icon: "globe",
            detail: [{ text: "3 to send", tone: "ok" }],
            about: shop,
          },
        },
      ],
    });
    const user = userEvent.setup();
    mount(<StatusItems slot="footer" />);
    await user.click(await screen.findByRole("button", { name: /12 orders/ }));
    const pane = await screen.findByRole("region", { name: "12 orders" });
    expectPaneStructure(pane);
    await user.click(within(pane).getByRole("button", SIGN));
    await user.click(screen.getByText(shop.where as string));
    expect(screen.getByRole("dialog", SIGN)).toBeInTheDocument();
    expect(pane).toBeInTheDocument();
    await user.keyboard("{Escape}"); // the lines first
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(pane).toBeInTheDocument();
    await user.keyboard("{Escape}");
    await waitFor(() => expect(pane).not.toBeInTheDocument());
  });

  it("stands beside a panel's tabs, or its title when the panel is alone", async () => {
    const user = userEvent.setup();
    const two = render(<Panels all={[panel("Orders", { what: "Since midnight." }), panel("Notes", null)]} />);
    expect(within(screen.getByRole("tablist")).queryByRole("button")).toBeNull(); // a list of tabs holds only tabs
    await user.click(screen.getByRole("button", SIGN));
    expect(screen.getByRole("dialog", SIGN)).toHaveTextContent("Since midnight.");
    await user.keyboard("{Escape}");
    screen.getByRole("tab", { name: "Orders" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Notes" })).toHaveFocus();
    expect(screen.queryByRole("button", SIGN)).toBeNull();
    two.unmount();
    render(<Panels all={[panel("Orders", { what: "Since midnight." })]} />);
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(screen.getByText("Orders")).toBeInTheDocument();
    expect(screen.getByRole("button", SIGN)).toBeInTheDocument();
  });

  it("is part of the plugin SDK, for a chart or table on a plugin's own page", async () => {
    expect(viewSDK.features).toContain("about-numbers");
    const { AboutNumbers: Sign } = viewSDK;
    const user = userEvent.setup();
    render(<Sign about={{ where: "The shop's own order list." }} />);
    await user.click(screen.getByRole("button", SIGN));
    expect(screen.getByRole("dialog", SIGN)).toHaveTextContent("Where fromThe shop's own order list.");
  });
});
