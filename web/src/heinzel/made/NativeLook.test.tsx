import { readdirSync, readFileSync } from "node:fs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockApi } from "@/test/render";
import { MadeInTurn } from "./MadeInTurn";
import { type Face, NativeFace, ROOMS } from "./NativeFace";
import { colour, isNode } from "./nativeTree";

const SESSION = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const SAMPLES = `${process.cwd()}/../apple/tests/fixtures/heinzel-cards`;
const sample = (name: string) => JSON.parse(readFileSync(`${SAMPLES}/${name}.json`, "utf8"));
const artifact = (places: string[]) => ({
  artifact_id: "art-00000001",
  kind: "widget",
  title: "Merged today",
  shows: { kind: "page", html: "", script: "", data: [], rules: [] },
  places,
  size: "medium",
  every: null,
  order: 0,
  made_at: "2026-12-26T10:00:00Z",
  native: { faces: {}, memory: {}, paint: [], german: false, typed: [] },
});
const made = (places: string[]) => ({
  artifact: artifact(places),
  session_id: SESSION,
  name: "Berry",
  look: { age: "grown", build: "regular", accessories: [] },
  version: 1,
  saved_at: "2026-12-26T10:00:00Z",
  shown_in: "turn-1",
  turns: ["turn-1"],
  goes_on: "",
  asks: [],
  makes_itself: false,
  after_reading: false,
});

let there: boolean;
let sent: unknown[];
let more: object;
let goesOn: object;
let refused: string;
const preview = () => ({
  card: sample("merged-prs"),
  design: "d1",
  addresses: ["https://example.com/pulls"],
  on_devices: there,
  note: "",
  pictures: {},
  ...more,
});

beforeEach(() => {
  there = false;
  sent = [];
  more = {};
  goesOn = {};
  refused = "";
  mockApi({
    "/api/heinzel/artifacts": () => ({ artifacts: [{ ...made(there ? ["chat", "device"] : ["chat"]), ...goesOn }] }),
    "/api/heinzel/stop-device-readings": async (request: Request) => {
      sent.push(await request.clone().json());
      goesOn = {};
      return preview();
    },
    "/api/heinzel/device-preview": preview,
    "/api/heinzel/put-on-devices": async (request: Request) => {
      const body = (await request.clone().json()) as { on: boolean };
      if (refused) return { status: 409, body: { error: refused } };
      sent.push(body);
      there = body.on;
      return preview();
    },
  });
});

const show = () =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <MadeInTurn sessionId={SESSION} turnId="turn-1" newest />
      </MemoryRouter>
    </QueryClientProvider>,
  );

describe("a widget for the devices, below the answer that made it", () => {
  it("shows the two first sizes, every address in full, and goes there for the design that was shown", async () => {
    show();
    expect(await screen.findByText("https://example.com/pulls")).toBeVisible();
    expect(screen.getAllByRole("img").map((face) => face.getAttribute("data-face"))).toEqual(["small", "medium"]);
    await userEvent.click(screen.getByRole("button", { name: "Put it on your devices" }));
    await waitFor(() =>
      expect(sent).toEqual([{ session_id: SESSION, artifact_id: "art-00000001", design: "d1", on: true }]),
    );
    expect(await screen.findByRole("button", { name: "Take it off your devices" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Put it on Today" })).toBeNull();
  });

  it("says why hz did not put it there, such as while widgets are switched off", async () => {
    refused = "Widgets on your devices are switched off.";
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Put it on your devices" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(refused);
    expect(sent).toEqual([]);
  });

  it("shows the sizes of the Lock Screen on a press, and says what a locked iPhone still shows", async () => {
    more = { note: "On the Lock Screen this widget hides private values." };
    show();
    await userEvent.click(await screen.findByRole("button", { name: "All sizes" }));
    expect(screen.getByText("Lock Screen, wide")).toBeVisible();
    expect(screen.getByText(/hides private values/)).toBeVisible();
  });

  it("shows what hz reads again for it, and ends that with one press while the widget stays", async () => {
    there = true;
    const data = [{ name: "prs", read: { tool: "counter", args: {}, pick: "rows", every: 3600, there: true } }];
    const { shows, ...rest } = artifact(["chat", "device"]);
    goesOn = {
      artifact: { ...rest, shows: { ...shows, data } },
      goes_on: "Every hour by itself while their devices show it.",
      calls: ['prs: counter, every hour\n"unit": "day"'],
    };
    show();
    await userEvent.click(await screen.findByText("Every hour by itself while their devices show it."));
    expect(screen.getByText(/"unit": "day"/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    await waitFor(() => expect(sent).toEqual([{ session_id: SESSION, artifact_id: "art-00000001" }]));
    await waitFor(() => expect(screen.queryByText(/by itself/)).toBeNull());
    expect(screen.getByRole("button", { name: "Take it off your devices" })).toBeVisible();
  });

  it("tells the Mac's app which cards are another", async () => {
    const postMessage = vi.fn();
    vi.stubGlobal("webkit", { messageHandlers: { heinzelWidgetCards: { postMessage } } });
    there = true;
    const { MadeInBar } = await import("./MadeInBar");
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MadeInBar />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(postMessage).toHaveBeenCalledExactlyOnceWith({ changed: ["art-00000001"] }));
    vi.unstubAllGlobals();
  });
});

describe("a face", () => {
  const names = readdirSync(SAMPLES).flatMap((file) => (file.endsWith(".json") ? [file.slice(0, -5)] : []));
  it.each(names.filter((name) => name !== "cards"))("draws every size of the sample %s", (name) => {
    const { faces } = sample(name) as { faces: Record<string, unknown> };
    for (const size of Object.keys(ROOMS) as Face[]) {
      const face = faces[size];
      if (!isNode(face)) continue;
      const { container, unmount } = render(<NativeFace size={size} face={face} label={name} />);
      expect(container.querySelector("[data-face]")?.firstElementChild?.childElementCount).toBe(1);
      expect(container.querySelector("a, button, script, iframe")).toBeNull();
      unmount();
    }
  });

  it("keeps words as words, and takes no colour but its own", () => {
    const evil = "<img src=x onerror=alert(1)>";
    const color = { light: "url(https://example.com/x)", dark: "#ffffff" };
    const root = { is: "link", to: "https://example.com", parts: [{ is: "text", words: evil, color }] };
    const { container } = render(<NativeFace size="medium" face={{ root }} label="x" />);
    expect(screen.getByText(evil)).toBeInTheDocument();
    expect(container.querySelector("img, a")).toBeNull();
    expect(container.innerHTML).not.toContain("url(");
    expect(colour("constructor", false)).toBeUndefined();
    expect(colour({ light: "#112233" }, true)).toBe("#112233");
  });

  it("says what stands in for a part it does not know", () => {
    render(<NativeFace size="small" face={{ root: { is: "hologram", else: "3 of 8" } }} label="x" />);
    expect(screen.getByText("3 of 8")).toBeInTheDocument();
  });
});
