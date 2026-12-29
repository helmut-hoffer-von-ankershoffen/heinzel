// The MCP servers in Settings: what waits for the person stands first, everything is on the page, and what only
// Settings says stands under each row.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import type { PlaceState } from "@/heinzel/places/places";
import { expectAccessible, mockApi } from "@/test/render";
import { alreadyBrings } from "./ConnectorsSection";
import { McpConnectors } from "./McpConnectors";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const place = (name: string, state: PlaceState, more: object = {}) => ({
  ...{ place: `known:${name}`, name, about: `What ${name} is for.`, letter: name[0], picture: null, tools: 3, state },
  ...{ why: "", signing_in: null, account: "", since: null, by_itself: "no", last_used: null, last_fault: null },
  ...{ yes_as: state === "ready" ? `mcp:${name}` : null, source: "known" },
  ...more,
});
const show = (at = "/", words = "", more: Record<string, unknown> = {}) => {
  let places = [
    place("Papers", "ready", { last_fault: { text: "Papers stopped.", at: "2026-12-26T06:10:00Z" }, source: "claude" }),
    place("Mailbox", "sign-in"),
    place("Trains", "ready"),
    place("Garage", "expired"),
    place("House", "off"),
    place("Bank", "not-possible", { why: "Its maker lets in only apps it knows." }),
  ];
  const list = () => ({ places, hidden: [{ place: "known:maps", name: "Maps" }], machine: "Mac mini", here: true });
  const api = mockApi({
    "/api/heinzel/tool-places": list,
    "/api/heinzel/add-place": () => {
      places = [...places, place("Garden", "sign-in", { source: "added" })];
      return list();
    },
    "/api/heinzel/switch-place": list,
    "/api/heinzel/show-place": list,
    "/api/heinzel/sessions": { sessions: [{ session_id: helmi, name: "Helmi", state: "awake", activity: "idle" }] },
    "/api/heinzel/jobs": { session_id: helmi, jobs: [], asks: [], access: { may: [{ kind: "read", data: "mail" }] } },
    "/api/heinzel/ask-access": { session_id: helmi, ask_id: "a1" },
    ...more,
  });
  render(
    <Providers client={queryClient()}>
      <MemoryRouter initialEntries={[at]}>
        <McpConnectors words={words} already={({ name }) => (name === "Mailbox" ? "hz has your mail already." : "")} />
      </MemoryRouter>
    </Providers>,
  );
  const sent = async (end: string) => {
    await expect.poll(() => api.calls.some(({ url }) => url.endsWith(end))).toBe(true);
    return api.calls
      .findLast(({ url }) => url.endsWith(end))
      ?.clone()
      .json();
  };
  return { ...api, sent, user: userEvent.setup() };
};
const group = async (name: string) => within(await screen.findByRole("region", { name }));

it("shows every connector in its group, what waits for the person first", async () => {
  show();
  // What was connected and broke; what never was is only an offer.
  const broke = await group("Needs attention");
  expect(broke.getByText("Garage")).toBeInTheDocument();
  expect(broke.getByText("Papers")).toBeInTheDocument();
  expect((await group("Active")).getByText("Trains")).toBeInTheDocument();
  expect((await group("You could connect")).getByText("Mailbox")).toBeInTheDocument();
  expect((await group("Off")).getByText("House")).toBeInTheDocument();
  expect((await group("Needs another way")).getByText("Bank")).toBeInTheDocument();
  expect(screen.getByText("Its maker lets in only apps it knows.")).toBeInTheDocument();
  const [first, second] = screen.getAllByRole("region");
  expect([first, second].map((region) => within(region as HTMLElement).getByRole("heading").textContent)).toEqual([
    "Needs attention",
    "Active",
  ]);
  expect(screen.getByText(/^Papers stopped\. \(/)).toBeInTheDocument();
  expect(screen.getByText("hz has your mail already.")).toBeInTheDocument();
  await expectAccessible(document.body);
});

it("switches on all of the Claude account with one press, and says what keeps hz from it", async () => {
  const mail = place("Letters", "off", { source: "account" });
  const account = { asking: false, could: 25, says: "" };
  const list = { places: [mail], hidden: [], machine: "Mac mini", here: true, account };
  const on = { ...list, places: [{ ...mail, state: "signed-in" }], account: { ...account, could: 0 } };
  let now: object = list;
  const { user } = show("/", "", {
    "/api/heinzel/tool-places": () => now,
    "/api/heinzel/use-account": () => {
      now = on;
      return on;
    },
  });
  await user.click(await screen.findByRole("button", { name: "Use the 25 connected in your Claude account" }));
  expect(await screen.findByRole("switch", { name: "Letters" })).toBeChecked();
  expect(screen.queryByRole("button", { name: /Claude account/ })).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Details of Letters" }));
  expect(screen.getByText(/^It is connected in your Claude account/)).toBeInTheDocument();
  await expectAccessible(document.body);
});

it("says in one line why the Claude account can’t be used", async () => {
  const account = { asking: false, could: 0, says: "Sign in to Claude on this Mac." };
  show("/", "", { "/api/heinzel/tool-places": { places: [], hidden: [], machine: "", here: true, account } });
  expect(await screen.findByText("Sign in to Claude on this Mac.")).toBeInTheDocument();
});

it("leaves a group out that has nothing in it, and finds by words", async () => {
  show("/", "trains");
  await group("Active");
  expect(screen.queryByRole("region", { name: "Needs attention" })).not.toBeInTheDocument();
  expect(screen.queryByText("House")).not.toBeInTheDocument();
});

it("says whose it is, switches it off for all, and asks for the jobs of one Heinzel", async () => {
  const { user, sent } = show();
  await user.click(await screen.findByRole("button", { name: "Details of Papers" }));
  expect(screen.getByText(/^It comes from your Claude settings/)).toBeInTheDocument();
  await user.click(screen.getByRole("switch", { name: "Papers" }));
  expect(await sent("/switch-place")).toEqual({ place: "known:Papers", on: false });
  await user.click(await screen.findByRole("switch", { name: "Helmi" }));
  expect(await sent("/ask-access")).toEqual({
    session_id: helmi,
    access: {
      may: [
        { kind: "read", data: "mail" },
        { kind: "tools", place: "mcp:Papers", changes: false },
      ],
    },
  });
});

it("opens the field for another address by its link, and puts https before a bare one", async () => {
  const { user, sent } = show("/?settings=connectors&connect=new");
  const field = await screen.findByRole("textbox", { name: "The address of the connector" });
  expect(field).toHaveFocus();
  await user.type(field, "mcp.example.org/garden{Enter}");
  expect(await sent("/add-place")).toEqual({ address: "https://mcp.example.org/garden" });
  expect((await group("You could connect")).getByText("Garden")).toBeInTheDocument();
  // It closes once every list that is shown has been read again, a moment after the first one shows the new one.
  await waitFor(() => expect(screen.queryByRole("textbox")).not.toBeInTheDocument());
});

it("keeps what was typed when hz says no, and says why", async () => {
  const { user } = show("/?connect=new", "", {
    "/api/heinzel/add-place": { status: 422, body: { error: "There is no MCP server at this address." } },
  });
  const field = await screen.findByRole("textbox");
  await user.type(field, "https://example.org{Enter}");
  expect(await screen.findByText(/There is no MCP server at this address/)).toBeInTheDocument();
  expect(field).toHaveValue("https://example.org");
});

it("brings back what was removed", async () => {
  const { user, sent } = show();
  await user.click(await screen.findByRole("button", { name: "Bring Maps back" }));
  expect(await sent("/show-place")).toEqual({ place: "known:maps" });
});

it("offers to try again when the list can't be read", async () => {
  show("/", "", { "/api/heinzel/tool-places": { status: 500, body: { error: "It broke." } } });
  expect(await screen.findByText("The connectors can’t be shown right now.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
});

it.each([
  ["Google Calendar", "hz’s Google plugin already brings your mail and calendar."],
  ["Gmail", "hz’s Google plugin already brings your mail and calendar."],
  ["GitHub", "hz’s GitHub plugin already brings your issues."],
  ["Papers", ""],
])("says what the other way to %s already gives", (name, says) => {
  const plugins = [
    { title: "GitHub", kinds: ["tracker"] },
    { title: "Google", kinds: ["mail", "calendar", "team-graph"] },
  ];
  expect(alreadyBrings(name, plugins)).toBe(says);
});
