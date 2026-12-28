import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { CREW_LINE, CREW_LINE_FAR, OutsideAgents } from "./OutsideAgents";

const larch = {
  agent: "here:Claude on larch",
  name: "Claude on larch",
  company: "Anthropic",
  token: false,
  last_used: "2026-03-04T19:00:00Z",
  tasks: 3,
  open: 1,
  hears: ["mail"],
  away: false,
};

it("lists each agent with its last use, takes its access away and lets it in again", async () => {
  let now = {
    on: true,
    tokens: false,
    agents: [larch, { ...larch, agent: "token:nele", name: "nele", company: null, last_used: null }],
  };
  const set = (away: boolean) => {
    now = {
      on: true,
      tokens: false,
      agents: now.agents.map((each) => (each.agent === larch.agent ? { ...each, away, hears: [] } : each)),
    };
    return now;
  };
  const { calls } = mockApi({
    "/api/heinzel/outside-agents": () => now,
    "/api/heinzel/take-away-agent": () => set(true),
    "/api/heinzel/let-agent-in": () => set(false),
  });
  renderPage(<OutsideAgents />);
  const [first, second] = await screen.findAllByRole("listitem");
  expect(first).toHaveTextContent("Claude on larch (Anthropic)");
  expect(first).toHaveTextContent("Tasks: 3");
  expect(first).toHaveTextContent("May hear about: your mail");
  expect(second).toHaveTextContent("nele (AI company not known)");
  expect(second).toHaveTextContent("Not used yet");
  await expectAccessible(document.body);
  await userEvent.click(within(first as HTMLElement).getByRole("button", { name: "Take away: Claude on larch" }));
  expect(await screen.findByText("You took its access away.")).toBeVisible();
  expect(await posted(calls, "/heinzel/take-away-agent")[0]?.json()).toEqual({ agent: larch.agent });
  await userEvent.click(screen.getByRole("button", { name: "Let in again: Claude on larch" }));
  await waitFor(() => expect(screen.queryByText("You took its access away.")).toBeNull());
});

it("says so when there is none yet", async () => {
  mockApi({ "/api/heinzel/outside-agents": { on: true, tokens: false, agents: [] } });
  renderPage(<OutsideAgents />);
  expect(await screen.findByText("None yet.")).toBeVisible();
});

it("is on at first and is switched off here", async () => {
  let on = true;
  const { calls } = mockApi({
    "/api/heinzel/outside-agents": () => ({ on, tokens: false, agents: [] }),
    "/api/system/config/set": () => {
      on = false;
      return "/config.toml";
    },
  });
  renderPage(<OutsideAgents />);
  const here = await screen.findByRole("switch", { name: "Programs on this Mac" });
  expect(here).toBeChecked();
  expect(screen.getByRole("switch", { name: /Also agents with a token/ })).not.toBeChecked();
  expect(screen.getByText(CREW_LINE)).toBeVisible();
  expect(screen.getByText(CREW_LINE_FAR)).toBeVisible();
  await userEvent.click(here);
  await waitFor(() => expect(screen.getByRole("switch", { name: "Programs on this Mac" })).not.toBeChecked());
  const [sent] = posted(calls, "/system/config/set");
  expect(sent?.url).toContain("key=heinzel.outside_agents&value=false");
  expect(screen.queryByText(/hz system serve mcp --crew/)).toBeNull();
});
