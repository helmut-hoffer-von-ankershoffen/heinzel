import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { mockApi } from "@/test/render";
import { heard, MadePage } from "./MadePage";
import type { Made } from "./queries";

const made = {
  artifact: {
    artifact_id: "art-00000001",
    kind: "widget",
    title: "Clock",
    shows: { kind: "page", html: "", script: "//", data: [], rules: [] },
    places: ["today"],
    size: "medium",
    every: null,
    order: 0,
    made_at: "2026-12-26T10:00:00Z",
  },
  session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV",
  name: "Helmi",
  look: { age: "grown", build: "regular", accessories: [] },
  version: 1,
  saved_at: "2026-12-26T10:00:00Z",
  makes_itself: false,
  after_reading: false,
} as unknown as Made;

beforeEach(() => {
  mockApi({
    "/api/heinzel/artifact-value": () => ({
      read_at: "2026-12-26T10:00:00Z",
      widget: null,
      problem: "",
      script: "show(1)",
      html: "",
      data: {},
    }),
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <MadePage made={made} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
});

const says = (data: unknown, source: Window | null, ports: MessagePort[] = []) =>
  act(() => void window.dispatchEvent(new MessageEvent("message", { data, source, ports })));

describe("a widget with a script", () => {
  it("stands in a frame without this origin", async () => {
    const frame = await screen.findByTitle("Clock");
    expect(frame).toHaveAttribute("sandbox", "allow-scripts");
    expect(frame).toHaveAttribute("src", "/made-frame.html");
    expect(frame).not.toHaveAttribute("srcdoc");
  });

  it("hears its own frame only, and of that a height with an end", async () => {
    const frame = (await screen.findByTitle("Clock")) as HTMLIFrameElement;
    says({ made: 1, kind: "height", value: 333 }, window);
    expect(frame.style.height).toBe("48px");
    says({ made: 1, kind: "height", value: 1e9 }, frame.contentWindow);
    await waitFor(() => expect(frame.style.height).toBe("600px"));
  });

  it("tells the page its script and data on the page's own line, and never to whoever is in the frame", async () => {
    const frame = (await screen.findByTitle("Clock")) as HTMLIFrameElement;
    const aloud = vi.spyOn(frame.contentWindow as Window, "postMessage");
    const { port1, port2 } = new MessageChannel();
    const told = new Promise((done) => {
      port1.onmessage = ({ data }) => done(data);
    });
    says({ made: 1, kind: "ready" }, frame.contentWindow, [port2]);
    expect(await told).toMatchObject({ made: 1, kind: "start", script: "show(1)", data: {} });
    expect(aloud).not.toHaveBeenCalled();
    port1.close();
  });

  it("is one quiet line and a way to repair it when it broke", async () => {
    const frame = (await screen.findByTitle("Clock")) as HTMLIFrameElement;
    says({ made: 1, kind: "broken", why: "<b>slow</b>" }, frame.contentWindow);
    expect(await screen.findByText("There is a mistake in this widget.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Ask Helmi to repair it" })).toBeVisible();
    expect(screen.queryByTitle("Clock")).toBeNull();
  });

  it("knows three things to hear, and nothing else", () => {
    for (const odd of [
      null,
      1,
      "ready",
      {},
      { kind: "ready" },
      { made: 1, kind: "press" },
      { made: 1, kind: "height" },
    ])
      expect(heard(odd)).toBeNull();
    expect(heard({ made: 1, kind: "height", value: Number.NaN })).toBeNull();
    expect(heard({ made: 1, kind: "broken", why: "toString" })).toEqual({ kind: "broken", why: "script" });
  });
});
