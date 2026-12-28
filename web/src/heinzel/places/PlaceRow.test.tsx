// One connector in each of its states, and the one press that connects it: the row turns by itself, on this Mac and from
// a phone, and says so.
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import type { SchemaSignInFlow } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { resetSignedIn } from "@/layout/signedIn";
import { expectAccessible, mockApi } from "@/test/render";
import { PlaceRow } from "./PlaceRow";
import { found, grouped, type ToolPlace, useToolPlaces } from "./places";

const plain: ToolPlace = {
  ...{ place: "known:alphaxiv", name: "alphaXiv", about: "Finds scientific papers.", letter: "aX", picture: null },
  ...{ tools: null, state: "sign-in", why: "", account: "", since: null, signing_in: null },
  ...{ by_itself: "no", yes_as: null, last_used: null, last_fault: null, off_here: false, source: "known" },
  ...{ link: "", needs_files: false },
};
const flow = {
  ...{ id: "f1", connector: plain.place, state: "waiting", opened: true, message: "", account: "" },
  ...{ started_at: "2026-12-26T09:15:00Z", finished_at: null },
  progress: { url: "https://example.com/authorize", code: "", finish_on: "host", asks: "", message: "" },
} as unknown as SchemaSignInFlow;

let place = plain;
let now = flow;
function List({ here, session }: { here: boolean; session?: string }) {
  const { data } = useToolPlaces();
  return data?.places.map((one) => (
    <PlaceRow key={one.place} place={one} here={here} machine={data.machine} session={session} count />
  ));
}
const shown = (here = true, session?: string) => {
  const api = mockApi({
    "/api/heinzel/tool-places": () => ({ places: [place], hidden: [], machine: "Mac mini", here }),
    "/api/system/connector/connect": () => now,
    "/api/system/connector/flow": () => now,
    "/api/system/connector/open": () => now,
    "/api/system/connector/cancel": () => {
      now = { ...now, state: "cancelled" };
      return now;
    },
    "/api/heinzel/switch-place": () => ({ places: [place], hidden: [], machine: "Mac mini", here }),
    "/api/heinzel/open-file-access": () => ({ places: [place], hidden: [], machine: "Mac mini", here }),
    "/api/heinzel/refresh-place": () => ({
      ...{ places: [place], hidden: [], machine: "Mac mini", here },
      ...{ said: "2 tools are new.", came: [], went: [], waits: [] },
    }),
  });
  return { ...api, ...render(<Providers client={queryClient()}>{<List here={here} session={session} />}</Providers>) };
};
beforeEach(() => {
  place = plain;
  now = flow;
  resetSignedIn();
  sessionStorage.setItem("hz.token", "fictional-authority");
});

it("connects with one press on this Mac: it waits for the browser, then the row works and says so", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  const { container } = shown();
  await user.click(await screen.findByRole("button", { name: "Connect alphaXiv" }));
  expect(screen.queryByRole("switch")).not.toBeInTheDocument(); // one thing to press, and no second word for it
  expect(await screen.findByText("Waiting for the browser…")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus(); // the same button
  expect(screen.queryByRole("link")).not.toBeInTheDocument(); // hz has opened the page itself
  await expectAccessible(container);
  now = { ...flow, state: "succeeded" };
  place = { ...plain, state: "signed-in" };
  await act(() => vi.advanceTimersByTimeAsync(1600));
  expect(await screen.findByText("Connected to alphaXiv")).toBeInTheDocument();
  expect(await screen.findByRole("switch", { name: "alphaXiv" })).toBeChecked();
  expect(screen.getByText("On")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Connect alphaXiv|Cancel/ })).not.toBeInTheDocument();
  await act(() => vi.advanceTimersByTimeAsync(31_000));
  expect(screen.queryByText("Connected to alphaXiv")).not.toBeInTheDocument();
  vi.useRealTimers();
});

it("names the Mac from another device, opens the page there again, and opens one here that any device can answer", async () => {
  const { calls, unmount } = shown(false);
  await userEvent.click(await screen.findByRole("button", { name: "Connect alphaXiv" }));
  expect(await screen.findByText("Say yes in the browser on Mac mini.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Open the page again" }));
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/connector/open"))).toBe(true));
  const connect = calls.find((call) => call.url.endsWith("/connector/connect"));
  expect(await connect?.clone().json()).toEqual({ name: plain.place, wait: false, show: true });
  unmount();
  const progress = {
    url: "https://example.com/device",
    code: "AB-12",
    finish_on: "anywhere",
    asks: "",
    message: "",
  } as const;
  now = { ...flow, id: "f2", progress };
  shown(false);
  await userEvent.click(await screen.findByRole("button", { name: "Connect alphaXiv" }));
  expect(await screen.findByRole("link", { name: "Go on at alphaXiv" })).toHaveAttribute("href", progress.url);
  expect(screen.getByText("AB-12")).toBeInTheDocument();
});

it("says first who sends you to whose page, and opens it only on a press", async () => {
  const asks = "Bakery asks you to sign in at example.com, which is another house.";
  const progress = { url: "https://example.com/authorize", code: "", finish_on: "host", asks, message: "" } as const;
  now = { ...flow, id: "f4", opened: null, progress };
  const { calls } = shown();
  await userEvent.click(await screen.findByRole("button", { name: "Connect alphaXiv" }));
  expect(await screen.findByText(asks)).toBeInTheDocument();
  expect(screen.queryByText("Waiting for the browser…")).not.toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith("/connector/open"))).toBe(false);
  now = { ...now, opened: true };
  await userEvent.click(screen.getByRole("button", { name: "Open the page" }));
  expect(await screen.findByText("Waiting for the browser…")).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith("/connector/open"))).toBe(true);
});

it("is not connected again after Cancel, and says why it didn't work", async () => {
  shown();
  await userEvent.click(await screen.findByRole("button", { name: "Connect alphaXiv" }));
  await userEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  expect(await screen.findByRole("button", { name: "Connect alphaXiv" })).toBeEnabled();
  now = { ...flow, id: "f3", state: "timed-out", message: "Nobody said yes in five minutes." };
  await userEvent.click(screen.getByRole("button", { name: "Connect alphaXiv" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Nobody said yes in five minutes.");
});

it("shows a sign-in that another device began, and one that no longer holds", async () => {
  place = { ...plain, signing_in: "f1" };
  const { unmount } = shown();
  expect(await screen.findByText("Waiting for the browser…")).toBeInTheDocument();
  unmount();
  place = { ...plain, state: "expired", why: "alphaXiv no longer takes the sign-in." };
  shown();
  expect(await screen.findByText("Your sign-in to alphaXiv has run out. Connect again.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Connect alphaXiv" })).toBeInTheDocument();
});

it("does the rare things behind three dots, and says what came of them", async () => {
  place = { ...plain, state: "signed-in" };
  const { calls } = shown();
  await userEvent.click(await screen.findByRole("button", { name: "More about alphaXiv" }));
  expect(screen.getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
    "Refresh tools list",
    "Disconnect",
    "Remove",
  ]);
  await userEvent.click(screen.getByRole("menuitem", { name: "Refresh tools list" }));
  expect(await screen.findByText("2 tools are new.")).toBeInTheDocument();
  const sent = calls.find((call) => call.url.endsWith("/refresh-place"));
  expect(await sent?.clone().json()).toEqual({ place: plain.place });
});

it("sorts what works first, and finds by name and by purpose", () => {
  const works = { ...plain, place: "a", name: "PubMed", about: "Finds medical papers.", state: "ready" as const };
  const off = { ...plain, place: "b", name: "Bakery", about: "", state: "off" as const };
  const never = { ...plain, place: "c", name: "GitHub", about: "", state: "not-possible" as const };
  const { usable, open, rest } = grouped([off, never, plain, works]);
  expect([usable, open, rest].map((some) => some.map(({ name }) => name))).toEqual([
    ["PubMed"],
    ["Bakery", "alphaXiv"],
    ["GitHub"],
  ]);
  expect(found([off, plain, works], "papers med").map(({ name }) => name)).toEqual(["PubMed"]);
  expect(found([off, plain, works], " ")).toHaveLength(3);
});

it("is switched off for one chat alone, and on again with one press", async () => {
  place = { ...plain, state: "ready", tools: 21 };
  const { calls } = shown(true, "hz-one");
  expect(await screen.findByText("Finds scientific papers · 21 tools")).toBeInTheDocument();
  const turn = screen.getByRole("switch", { name: "alphaXiv in this chat" });
  expect(turn).toBeChecked();
  place = { ...place, off_here: true };
  await userEvent.click(turn);
  expect(await screen.findByText("Off")).toBeInTheDocument();
  await waitFor(() => expect(turn).toBeEnabled());
  expect(turn).not.toBeChecked();
  await userEvent.click(turn);
  const sent = () => calls.filter((call) => call.url.endsWith("/switch-place"));
  await waitFor(() => expect(sent()).toHaveLength(2));
  expect(await Promise.all(sent().map((call) => call.clone().json()))).toEqual([
    { place: plain.place, on: false, session_id: "hz-one" },
    { place: plain.place, on: true, session_id: "hz-one" },
  ]);
});

it("is checked until it has answered once, and says so when it doesn't answer", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  place = { ...plain, state: "unknown" };
  const { calls } = shown(true, "hz-one");
  expect(await screen.findByText("Checking…")).toBeInTheDocument();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();
  place = { ...plain, state: "sign-in" };
  await act(() => vi.advanceTimersByTimeAsync(1100));
  expect(await screen.findByRole("button", { name: "Connect alphaXiv" })).toBeInTheDocument();
  const asked = calls.length;
  await act(() => vi.advanceTimersByTimeAsync(5000));
  expect(calls).toHaveLength(asked); // not asked again once it is known
  vi.useRealTimers();
});

it("says why a place never answered, and can still be used", async () => {
  place = { ...plain, state: "unknown", last_fault: { at: "2026-12-26T09:15:00Z", text: "alphaXiv did not answer." } };
  shown();
  expect(await screen.findByText("alphaXiv did not answer.")).toBeInTheDocument();
  expect(screen.getByRole("switch", { name: "alphaXiv" })).toBeChecked();
  expect(screen.queryByText("Checking…")).not.toBeInTheDocument();
});

it("switches on one that is off everywhere for every Heinzel, also from a chat", async () => {
  place = { ...plain, state: "off" };
  const { calls } = shown(true, "hz-one");
  await userEvent.click(await screen.findByRole("switch", { name: "alphaXiv in this chat" }));
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/switch-place"))).toBe(true));
  const sent = calls.find((call) => call.url.endsWith("/switch-place"));
  expect(await sent?.clone().json()).toEqual({ place: plain.place, on: true });
});

it("connects in Claude what only Claude may connect, and looks there again when the person says so", async () => {
  const link = "https://claude.ai/customize/connectors";
  place = { ...plain, name: "Slack", state: "in-claude", why: "Works through your Claude account.", link };
  const opened = vi.spyOn(window, "open").mockReturnValue(null);
  const { calls } = shown();
  const go = await screen.findByRole("button", { name: "Connect in Claude: Slack" });
  expect(screen.getByText("Works through your Claude account.")).toBeInTheDocument();
  await expectAccessible(document.body);
  await userEvent.click(go);
  expect(opened).toHaveBeenCalledExactlyOnceWith(link, "_blank", "noopener,noreferrer");
  opened.mockRestore();
  await userEvent.click(await screen.findByRole("button", { name: "I’ve connected it" }));
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/refresh-place"))).toBe(true));
});

it("tries again what Claude could not reach, without a way to its page", async () => {
  const why = "Claude could not reach Slack. Try again.";
  place = { ...plain, name: "Slack", source: "account", state: "in-claude", why, link: "" };
  const { calls } = shown();
  expect(await screen.findByText(why)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Connect in Claude/ })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/refresh-place"))).toBe(true));
});

it("leaves disconnecting to Claude for what is connected there", async () => {
  place = { ...plain, name: "Slack", source: "account", state: "signed-in" };
  shown();
  await userEvent.click(await screen.findByRole("button", { name: "More about Slack" }));
  expect(await screen.findByRole("menuitem", { name: "Refresh tools list" })).toBeInTheDocument();
  expect(screen.queryByRole("menuitem", { name: "Disconnect" })).not.toBeInTheDocument();
});

it("says at once what to do about one that needs another way, without a button that does nothing", async () => {
  place = {
    ...plain,
    name: "Uber",
    state: "not-possible",
    why: "Works through your Claude account. Sign in to Claude.",
  };
  shown();
  expect(await screen.findByText(/Sign in to Claude\.$/)).toBeInTheDocument();
  expect(screen.getAllByRole("button")).toHaveLength(1);
  expect(screen.queryByText(/Not possible/)).not.toBeInTheDocument();
});

it("opens Full Disk Access for one that macOS keeps from its files, on that Mac only", async () => {
  const text = "macOS doesn't let it read your messages. Allow Heinzelmännchen Full Disk Access.";
  const last_fault = { text, at: "2026-12-28T09:00:00Z" };
  place = { ...plain, name: "iMessage", state: "ready", last_fault, needs_files: true };
  const { calls, unmount } = shown();
  expect(await screen.findByText(text)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Open System Settings" }));
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/open-file-access"))).toBe(true));
  unmount();
  shown(false);
  expect(await screen.findByText("Allow it in System Settings on Mac mini.")).toBeInTheDocument();
});
