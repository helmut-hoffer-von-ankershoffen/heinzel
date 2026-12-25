import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { widgetText } from "./Contributions";

const now = {
  kind: "graphic",
  label: "This computer",
  value: "Busy",
  tone: "warn",
  rows: [
    {
      label: "CPU",
      value: "40%",
      spark: { summary: "CPU 12 to 85 %, now 40 %", values: [12, 85, null, 40], scale: { low: 0, high: 100 } },
    },
    { label: "Disk", value: "71%" },
  ],
};
const history = {
  kind: "chart",
  title: "CPU, last hour",
  summary: "CPU 12 to 85 %, now 40 %",
  tone: "neutral",
  series: [
    { at: "12:00", value: 12 },
    { at: "12:01", value: 85 },
    { at: "12:02", value: null },
    { at: "12:03", value: 40 },
  ],
};
const cores = {
  ...history,
  title: "Cores, last hour",
  summary: "2 cores, busiest 93 %",
  strips: [
    { label: "Core 1", values: [0, 0.93, null, 0.5] },
    { label: "Core 2", values: [0.1, 0.2, null, null] },
  ],
};
const entry = {
  module: "resource",
  plugin: "heinzel-resource",
  order: 500,
  refresh: 60,
  problem: null,
  id: "resource:machine",
  slots: { today: true },
  widget: now,
  views: [
    { id: "now", label: "Now", widget: now },
    { id: "cpu", label: "CPU, last hour", widget: history },
    { id: "cores", label: "Cores", widget: cores },
  ],
  selected: null as string | null,
};

const mock = (widget: unknown) =>
  mockApi({
    ...shell,
    "/api/system/ui/status": [],
    "/api/system/ui/actions": [],
    "/api/system/ui/widgets": [widget],
    "/api/system/ui/select": [],
  });

const card = () => screen.findByRole("group", { name: "This computer" });
const selected = () => screen.getByRole("tab", { selected: true }).getAttribute("aria-label");
const writes = (calls: Request[]) =>
  calls
    .filter((call) => new URL(call.url).pathname === "/api/system/ui/select")
    .map((call) => `${call.method} ${new URL(call.url).search}`);

describe("A card with several views", () => {
  it("has a dot per view, announces a change and remembers it once", async () => {
    const { calls } = mock(entry);
    const user = userEvent.setup();
    renderAt("/");
    const group = await card();
    expect(within(group).getAllByRole("tab")).toHaveLength(3);
    expect(selected()).toBe("Now");
    expect(group.querySelector("[aria-live]")).toBeEmptyDOMElement();
    await expectAccessible(group);

    await user.click(within(group).getByRole("tab", { name: "Cores" }));
    await user.click(within(group).getByRole("tab", { name: "CPU, last hour" }));
    expect(selected()).toBe("CPU, last hour");
    expect(group.querySelector("[aria-live]")).toHaveTextContent("CPU, last hour, view 2 of 3");
    expect(group.querySelector('[data-view="now"]')).toHaveAttribute("inert");
    expect(group.querySelector('[data-view="cpu"]')).not.toHaveAttribute("inert");
    await waitFor(() => expect(writes(calls)).toEqual(["POST ?item=resource%3Amachine&view=cpu"]), { timeout: 3000 });
  });

  it("moves with the arrows and the Left and Right keys, stopping at the ends", async () => {
    mock(entry);
    const user = userEvent.setup();
    renderAt("/");
    const group = await card();
    (group.querySelector("[data-view-strip]") as HTMLElement).focus();
    await user.keyboard("{ArrowLeft}");
    expect(selected()).toBe("Now");
    await user.keyboard("{ArrowRight}{ArrowRight}{ArrowRight}");
    expect(selected()).toBe("Cores");
    expect(within(group).getByRole("button", { name: "Next view" })).toHaveAttribute("aria-disabled", "true");
    await user.click(within(group).getByRole("button", { name: "Previous view" }));
    expect(selected()).toBe("CPU, last hour");
    within(group).getByRole("tab", { selected: true }).focus();
    await user.keyboard("{ArrowRight}");
    expect(within(group).getByRole("tab", { name: "Cores" })).toHaveFocus();
  });

  it("follows a swipe, and ignores the positions its own glide passes", async () => {
    mock(entry);
    const user = userEvent.setup();
    renderAt("/");
    const group = await card();
    const strip = group.querySelector("[data-view-strip]") as HTMLDivElement;
    Object.defineProperty(strip, "clientWidth", { value: 300 });
    let left = 0;
    Object.defineProperty(strip, "scrollLeft", {
      get: () => left,
      set: (value: number) => {
        left = value;
      },
    });
    left = 310;
    fireEvent.scroll(strip);
    expect(selected()).toBe("CPU, last hour");
    expect(left).toBe(310); // the swipe is left to settle by itself

    await user.click(within(group).getByRole("tab", { name: "Now" }));
    expect(left).toBe(0);
    left = 200; // on the way there
    fireEvent.scroll(strip);
    expect(selected()).toBe("Now");
    fireEvent.pointerDown(strip); // a finger takes over
    left = 600;
    fireEvent.scroll(strip);
    expect(selected()).toBe("Cores");
  });

  it("shows the chosen view also when its glide was stopped on its way", async () => {
    mock(entry);
    const user = userEvent.setup();
    renderAt("/");
    const group = await card();
    const strip = group.querySelector("[data-view-strip]") as HTMLDivElement;
    Object.defineProperty(strip, "clientWidth", { value: 300 });
    await user.click(within(group).getByRole("tab", { name: "CPU, last hour" }));
    strip.scrollLeft = 90; // Tab reached a button there, and the browser stopped the glide to bring it into view
    fireEvent.scroll(strip);
    strip.scrollLeft = 0;
    fireEvent.scroll(strip);
    expect(selected()).toBe("CPU, last hour");
    await waitFor(() => expect(strip.scrollLeft).toBe(300));
    expect(selected()).toBe("CPU, last hour");
  });

  it("opens on the remembered view, or the first when that one is gone", async () => {
    mock({ ...entry, selected: "cores" });
    renderAt("/");
    await card();
    expect(selected()).toBe("Cores");
  });

  it("falls back to the first view for a forgotten id", async () => {
    mock({ ...entry, selected: "removed" });
    renderAt("/");
    await card();
    expect(selected()).toBe("Now");
  });

  it("draws sparkline tiles, gaps and heat strips with their words", async () => {
    mock(entry);
    renderAt("/");
    const group = await card();
    const spark = group.querySelector('[data-view="now"] svg[role="img"]') as SVGElement;
    expect(spark).toHaveAttribute("aria-label", "CPU 12 to 85 %, now 40 %");
    expect(spark.querySelectorAll("polyline")).toHaveLength(2); // a gap breaks the line
    expect(spark.querySelector("[data-now]")).toBeInTheDocument();
    expect(group.querySelector('[data-view="cpu"]')?.querySelectorAll("polyline")).toHaveLength(2);
    expect(group.querySelector('[data-view="cpu"]')).toHaveTextContent("No data");

    const heat = group.querySelector('[data-view="cores"]') as HTMLElement;
    const cells = heat.querySelectorAll('[data-strip="Core 1"] rect');
    expect([...cells].map((cell) => cell.getAttribute("height"))).toEqual(["1", "5", "3"]);
    expect(heat).toHaveTextContent("2 cores, busiest 93 %");
    expect(within(heat).getByRole("row", { name: "Core 2 No data 20%", hidden: true })).toBeInTheDocument();
    expect(widgetText(now as never)).toContain("[CPU 12 to 85 %, now 40 %]");
  });

  it("leaves a card without views as it was", async () => {
    const { views: _, selected: __, ...plain } = entry;
    mock(plain);
    renderAt("/");
    expect(await screen.findByText("This computer")).toBeInTheDocument();
    expect(screen.queryByRole("tablist", { name: "Views" })).not.toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "This computer" })).not.toBeInTheDocument();
  });
});
