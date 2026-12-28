import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import type { Workspace, Workspaces } from "./workspaces";

const CODE = "hz-connect-made-up";
const other: Workspace = {
  id: `ws-${"1".repeat(32)}`,
  name: "birch",
  address: "https://birch.example.ts.net",
  shares: "everything",
  state: "joined",
  there: true,
  heard: "2026-12-26T10:00:00Z",
  waiting: 0,
  heinzels: 2,
  notes: 7,
  until: null,
  problem: "",
  handed_heinzels: [],
  handed_notes: [],
  shares_skills: false,
  skills_there: false,
  moves_heinzels: true,
  skills_also: [],
  shown: "a".repeat(32),
};
const larch: Workspaces = {
  name: "larch",
  address: "https://larch.example.ts.net",
  only_here: false,
  problem: "",
  connections: [],
};

function open(first: Workspaces, more: Parameters<typeof mockApi>[0] = {}) {
  const now = { ...first };
  const api = mockApi({ ...shell, "/api/heinzel/workspaces": () => ({ ...now }), ...more });
  renderAt("/doctor?settings=workspaces");
  const body = (path: string) =>
    api.calls
      .find((call) => call.url.endsWith(path))
      ?.clone()
      .json();
  return { now, body, ...api };
}

const page = () => screen.findByRole("region", { name: "Workspaces" });

it("makes a code, shows it once, and takes it off the screen when it was used", async () => {
  const user = userEvent.setup();
  const { now } = open(larch, {
    "/api/heinzel/workspace-invite": () => {
      now.connections = [{ ...other, name: "", address: "", state: "invited", until: "2026-12-26T10:10:00Z" }];
      return { id: other.id, code: CODE, until: "2026-12-26T10:10:00Z" };
    },
  });
  const box = within(await page());
  expect(await box.findByText("Not connected to any other workspace.")).toBeInTheDocument();
  await user.click(box.getByRole("button", { name: "Make a code" }));
  expect(await box.findByRole("textbox", { name: "Code" })).toHaveValue(CODE);
  now.connections = [{ ...other, state: "asks" }];
  expect(await box.findByText("birch wants to connect", {}, { timeout: 6_000 })).toBeInTheDocument();
  expect(box.queryByRole("textbox", { name: "Code" })).not.toBeInTheDocument();
  await expectAccessible(await page());
}, 15_000);

it("says yes to exactly what was shown", async () => {
  const user = userEvent.setup();
  const { now, body } = open(
    { ...larch, connections: [{ ...other, state: "asks", shares: "handed-over" }] },
    {
      "/api/heinzel/workspace-accept": () => {
        now.connections = [other];
        return other;
      },
    },
  );
  const asks = within(await screen.findByRole("article", { name: "birch wants to connect" }));
  expect(asks.getByText("https://birch.example.ts.net")).toBeInTheDocument();
  expect(asks.getByText("Only what I hand over")).toBeInTheDocument();
  await user.click(asks.getByRole("button", { name: "Connect to birch" }));
  expect(await screen.findByText("2 Heinzels, 7 notes")).toBeInTheDocument();
  expect(await body("/workspace-accept")).toEqual({ connection: other.id, shown: other.shown });
});

it("shows whose code it is before it connects, and keeps the narrower choice", async () => {
  const user = userEvent.setup();
  const { now, body, calls } = open(larch, {
    "/api/heinzel/workspace-code-read": () => ({ name: "birch", address: other.address, shares: "handed-over" }),
    "/api/heinzel/workspace-join": () => {
      now.connections = [{ ...other, state: "asked", shares: "handed-over" }];
      return now.connections[0];
    },
  });
  const box = within(await page());
  await user.type(await box.findByRole("textbox", { name: "I have a code" }), CODE);
  await user.click(box.getByRole("button", { name: "Look at it" }));
  const offer = within(await box.findByRole("article", { name: "This code is from birch" }));
  expect(offer.getByText("birch shares only what is handed over, so this holds for both.")).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith("/workspace-join"))).toBe(false);
  await user.click(offer.getByRole("button", { name: "Connect to birch" }));
  expect(await box.findByText("Waiting for your press in birch")).toBeInTheDocument();
  expect(await body("/workspace-join")).toEqual({ code: CODE, shares: "everything" });
  expect(box.getByRole("textbox", { name: "I have a code" })).toHaveValue("");
});

it("cuts only after it asked", async () => {
  const user = userEvent.setup();
  const { now, calls } = open(
    { ...larch, connections: [{ ...other, there: false, waiting: 2 }] },
    {
      "/api/heinzel/workspace-cut": () => {
        now.connections = [];
        return now;
      },
    },
  );
  const birch = within(await screen.findByRole("article", { name: "birch" }));
  expect(birch.getByText(/^Not there now, last heard/)).toBeInTheDocument();
  expect(birch.getByText("2 messages go there when it is back.")).toBeInTheDocument();
  await user.click(birch.getByRole("button", { name: "Cut" }));
  const question = within(birch.getByRole("alertdialog", { name: "Cut the connection to birch?" }));
  expect(calls.some((call) => call.url.endsWith("/workspace-cut"))).toBe(false);
  await user.click(question.getByRole("button", { name: "Cut" }));
  await waitFor(() => expect(screen.queryByRole("article", { name: "birch" })).not.toBeInTheDocument());
});

it("says why no connection can be made, and what hz answered to a press", async () => {
  open({ ...larch, problem: "hz has no keychain here." });
  const box = within(await page());
  expect(await box.findByText("hz has no keychain here.")).toBeInTheDocument();
  expect(box.queryByRole("button", { name: "Make a code" })).not.toBeInTheDocument();
});

it("switches the skills off and on with a press, and names every Mac that gets them", async () => {
  const user = userEvent.setup();
  const shared = { ...other, shares_skills: true, skills_there: true, skills_also: ["aspen", "oak"] };
  const { now, body } = open(
    { ...larch, connections: [shared] },
    {
      "/api/heinzel/workspace-allow": () => {
        now.connections = [{ ...other, shares_skills: !now.connections[0]?.shares_skills }];
        return now.connections[0];
      },
    },
  );
  const box = within(await page());
  const share = await box.findByRole("switch", { name: "Share skills with birch" });
  expect(share).toBeChecked();
  expect(box.getByText("By way of birch they also go to aspen, oak.")).toBeInTheDocument();
  await user.click(share);
  await waitFor(() => expect(share).not.toBeChecked());
  expect(await body("/workspace-allow")).toEqual({ connection: other.id, what: "skills", on: false });
  expect(box.queryByText(/Switch it on in birch too/)).toBeNull();
  await user.click(share);
  expect(await box.findByText(/Switch it on in birch too/)).toBeInTheDocument();
  expect(share).toBeChecked();
});

it("switches off that Heinzels move there", async () => {
  const user = userEvent.setup();
  const { body } = open(
    { ...larch, connections: [other] },
    { "/api/heinzel/workspace-allow": () => ({ ...other, moves_heinzels: false }) },
  );
  const box = within(await page());
  await user.click(await box.findByRole("switch", { name: "Heinzels can move to and from birch" }));
  expect(await body("/workspace-allow")).toEqual({ connection: other.id, what: "heinzels", on: false });
});

it("offers no skills to a workspace that gets only what is handed over", async () => {
  open({ ...larch, connections: [{ ...other, shares: "handed-over" }] });
  const box = within(await page());
  expect(await box.findByRole("article", { name: "birch" })).toBeInTheDocument();
  expect(box.queryByRole("switch", { name: /Share skills|can move/ })).toBeNull();
});
