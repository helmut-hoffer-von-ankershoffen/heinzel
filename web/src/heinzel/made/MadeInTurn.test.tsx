import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it } from "vitest";
import { mockApi } from "@/test/render";
import { MadeInTurn } from "./MadeInTurn";

const SESSION = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const page = (more: object = {}, places = ["chat"]) => ({
  artifact: {
    artifact_id: "art-00000001",
    kind: "widget",
    title: "PRs per day",
    shows: { kind: "page", html: "", script: "//", data: [], rules: [] },
    places,
    size: "medium",
    every: null,
    order: 0,
    made_at: "2026-12-26T10:00:00Z",
  },
  session_id: SESSION,
  name: "Helmi",
  look: { age: "grown", build: "regular", accessories: [] },
  version: 2,
  saved_at: "2026-12-26T10:00:00Z",
  shown_in: "turn-2",
  turns: ["turn-1", "turn-2", "turn-3"],
  goes_on: "",
  asks: [],
  makes_itself: false,
  after_reading: false,
  ...more,
});

let made: ReturnType<typeof page>[];
let data: object;
let sent: { path: string; body: unknown }[];

const press = async (request: Request) => {
  sent.push({ path: new URL(request.url).pathname, body: await request.clone().json() });
  return { artifacts: made };
};

beforeEach(() => {
  made = [page()];
  sent = [];
  data = {};
  mockApi({
    "/api/heinzel/artifact-value": () => ({
      read_at: "2026-12-26T10:00:00Z",
      widget: null,
      problem: "",
      html: "<p>Hello</p>",
      script: "",
      data,
    }),
    "/api/heinzel/artifacts": () => ({ artifacts: made }),
    "/api/heinzel/change-artifact": press,
    "/api/heinzel/answer-artifact": press,
  });
});

const show = (turnId: string) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <MadeInTurn sessionId={SESSION} turnId={turnId} newest />
      </MemoryRouter>
    </QueryClientProvider>,
  );

describe("a page below an answer", () => {
  it("stands below the answer that made it look so, with its maker outside the frame", async () => {
    show("turn-2");
    expect(await screen.findByTitle("PRs per day")).toHaveAttribute("sandbox", "allow-scripts");
    expect(screen.getByRole("button", { name: "by Helmi" })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Put it on Today" }));
    await waitFor(() =>
      expect(sent).toMatchObject([
        {
          path: "/api/heinzel/change-artifact",
          body: { session_id: SESSION, artifact_id: "art-00000001", place: "today" },
        },
      ]),
    );
  });

  it("is one line of hz below an answer that only changed how it goes on", async () => {
    made = [page({ goes_on: "Every hour by itself. Alert at 0." }, ["today", "chat"])];
    show("turn-3");
    expect(await screen.findByText(/Every hour by itself\. Alert at 0\./)).toBeVisible();
    expect(screen.queryByTitle("PRs per day")).toBeNull();
  });

  it("says how it goes on below the newest change alone, as an older answer set something else", async () => {
    made = [
      page({ goes_on: "Every hour by itself. Alert at 0.", turns: ["turn-1", "turn-2", "turn-3", "turn-4"] }, [
        "today",
        "chat",
      ]),
      { ...page(), artifact: { ...page().artifact, artifact_id: "art-00000002" }, shown_in: "turn-3" },
    ];
    show("turn-3");
    await screen.findByRole("region", { name: "PRs per day" });
    expect(screen.queryByText(/by itself/)).toBeNull();
  });

  it("shows at one press what hz reads for it, with all that goes along", async () => {
    made = [page({ goes_on: "Every hour by itself.", calls: ['prs: counter, every hour\n"unit": "day"'] })];
    show("turn-2");
    await userEvent.click(await screen.findByText("Every hour by itself."));
    expect(screen.getByText(/"unit": "day"/)).toBeVisible();
  });

  it("says from when it is what hz read only once", async () => {
    const shows = { kind: "page", html: "", script: "//", data: [{ name: "mail", read: { tool: "desk" } }], rules: [] };
    const plain = page();
    made = [{ ...plain, artifact: { ...plain.artifact, shows } }] as unknown as typeof made;
    data = { mail: { rows: [], as_of: "2026-12-26T10:00:00Z", state: "ok", failed_why: "" } };
    show("turn-2");
    expect(await screen.findByText(/^As of .*, not kept up to date$/)).toBeVisible();
  });

  it("asks for a yes in words of hz, and sends the version that was seen", async () => {
    made = [page({ asks: ["read counter_merged_by(unit=day) every hour"] })];
    show("turn-2");
    expect(await screen.findByText("read counter_merged_by(unit=day) every hour")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Yes, do this" }));
    await waitFor(() =>
      expect(sent).toEqual([
        {
          path: "/api/heinzel/answer-artifact",
          body: { session_id: SESSION, artifact_id: "art-00000001", version: 2, yes: true },
        },
      ]),
    );
  });
});
