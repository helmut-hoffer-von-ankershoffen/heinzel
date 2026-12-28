// "Inside NAME" is one view: small at the chat or large at its address, never both, and what was open, half written and
// focused stays when it changes places.
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router";
import { beforeEach, expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { HeinzelPage } from "@/heinzel/HeinzelPage";
import { snapshot } from "@/test/heinzelPage";
import { heinzelJobs, view } from "@/test/jobs";
import { mockApi } from "@/test/render";
import { InsideHost } from "./InsideHost";
import { useSayKnown } from "./known";
import { insidePath, openBeside, openPath } from "./parts";
import { ChatPlaceContext, forgetInside, setInside, useInside } from "./place";
import { SmallInside } from "./SmallInside";
import { useSlot } from "./slots";
import { useRoom } from "./useRoom";

const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const fritz = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";

function Chat({ of }: { of: string }) {
  const inside = useInside(of);
  const room = useRoom(of, [], inside.open);
  useSayKnown({ sessionId: of, room, work: null, stopping: false, turns: [], onCheckIn: undefined });
  return (
    <section aria-label="Chat">
      <button ref={inside.button} type="button" aria-expanded={inside.open} onClick={inside.toggle}>
        Look inside
      </button>
      <button ref={inside.picture} type="button" onClick={() => inside.go("customize", "who")}>
        Picture
      </button>
      <SmallInside of={inside} sessionId={of} name={of === helmi ? "Helmi" : "Fritz"} />
    </section>
  );
}

/** The shell in small: the page, the chat that the address names, and the one view. */
function App({ chat, beside = true }: { chat: boolean; beside?: boolean }) {
  const large = useSlot("page")?.sessionId ?? null;
  const of = new URLSearchParams(router.state.location.search).get("chat") ?? helmi;
  return (
    <ChatPlaceContext value={{ panel: "right", width: 360, large }}>
      <Outlet />
      {chat && <Chat key={of} of={of} />}
      <InsideHost beside={beside} pageSeen chatSeen={chat} />
    </ChatPlaceContext>
  );
}

let router: ReturnType<typeof createMemoryRouter>;
function show(at: string | { pathname: string; state: object }, { chat = true, beside = true, state = "awake" } = {}) {
  mockApi({
    "/api/heinzel/session": (request: Request) => {
      const id = new URL(request.url).searchParams.get("session_id") ?? helmi;
      return { ...snapshot, state, schedule: null, session_id: id, name: id === helmi ? "Helmi" : "Fritz" };
    },
    "/api/heinzel/sessions": { sessions: [] },
    "/api/heinzel/jobs": heinzelJobs({ jobs: [view()] }),
    "/api/heinzel/own-schedule": { session_id: helmi, entries: [], today: 0, a_day: 48 },
  });
  router = createMemoryRouter(
    [
      {
        element: <App chat={chat} beside={beside} />,
        children: [
          { path: "/", element: <p>Today</p> },
          { path: "/doctor", element: <p>Health</p> },
          { path: "/heinzel/:id", element: <HeinzelPage /> },
        ],
      },
    ],
    { initialEntries: ["/doctor", at], initialIndex: at === "/doctor" ? 0 : 1 },
  );
  render(
    <Providers client={queryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return userEvent.setup();
}
const views = () => document.querySelectorAll("[data-inside-view]");
const size = () => views()[0]?.getAttribute("data-size");
const press = (name: string | RegExp) => screen.findByRole("button", { name });
const selected = () => screen.getByRole("tab", { selected: true }).textContent;

beforeEach(() => {
  sessionStorage.setItem("hz.token", "test-token");
  forgetInside();
  setInside(false);
  openBeside("now");
});

it("grows into the page and goes back beside the chat, with its tab, a half-written job and the focus", async () => {
  const user = show("/doctor");
  await user.click(await press("Look inside"));
  await user.click(await screen.findByRole("tab", { name: "Customize" }));
  await user.click(await press("Add one"));
  const words = await screen.findByRole("textbox", { name: "What should Helmi do?" });
  await user.type(words, "Water the pl");
  await user.click(await press("Make it large"));
  await waitFor(() => expect(size()).toBe("page"));
  expect(router.state.location.pathname).toBe(`/heinzel/${helmi}`);
  expect(router.state.location.search).toBe("?inside=customize");
  expect(views()).toHaveLength(1);
  expect(screen.queryByRole("complementary"), "the small one is not drawn beside it").not.toBeInTheDocument();
  expect(screen.getByRole("textbox", { name: "What should Helmi do?" })).toBe(words);
  expect(words).toHaveValue("Water the pl");
  await user.type(words, "ants");
  await user.click(await press("Put it beside the chat"));
  await waitFor(() => expect(size()).toBe("beside"));
  expect(router.state.location.pathname, "the page one came from").toBe("/doctor");
  expect(words.isConnected).toBe(true);
  expect(words).toHaveValue("Water the plants");
  expect(selected()).toBe("Customize");
  expect(views()).toHaveLength(1);
});

it("leaves the large view with one Back, however many tabs were pressed, and the small one is there again", async () => {
  const user = show("/doctor");
  await user.click(await press("Look inside"));
  await user.click(await press("Make it large"));
  for (const tab of ["Crew", "Customize", "Done"]) await user.click(await screen.findByRole("tab", { name: tab }));
  expect(router.state.location.search).toBe("?inside=done");
  await waitFor(() => expect(selected()).toBe("Done"));
  await act(() => router.navigate(-1));
  expect(router.state.location.pathname).toBe("/doctor");
  await waitFor(() => expect(size()).toBe("beside"));
  expect(selected()).toBe("Done");
});

it("takes the focus on its title where the app is loaded anew at it, however one came there first", async () => {
  show({ pathname: `/heinzel/${helmi}`, state: { quiet: true } });
  await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Inside Helmi" })).toHaveFocus());
});

it("closes both with one press, and leads to the page one came from", async () => {
  const user = show("/doctor");
  await user.click(await press("Look inside"));
  await user.click(await press("Make it large"));
  await user.click(await press("Close the look inside Helmi"));
  expect(router.state.location.pathname).toBe("/doctor");
  expect(views()).toHaveLength(0);
  expect(await press("Look inside")).toHaveAttribute("aria-expanded", "false");
});

it("changes the tab of the large one from the picture, and never opens a second", async () => {
  const user = show(insidePath(helmi, "now"));
  expect(await screen.findByRole("tab", { name: "Now" })).toHaveAttribute("aria-selected", "true");
  await user.click(await press("Picture"));
  expect(selected()).toBe("Customize");
  expect(router.state.location.search).toBe("?inside=customize");
  expect(views()).toHaveLength(1);
  await user.click(await press("Picture"));
  expect(size(), "large, the picture only leads").toBe("page");
});

it.each([
  [`/heinzel/${helmi}`, "Customize"],
  [`/heinzel/${helmi}?inside=now`, "Now"],
  [`/heinzel/${helmi}?inside=done`, "Done"],
  [`/heinzel/${helmi}?inside=crew`, "Crew"],
  [`/heinzel/${helmi}?inside=somewhere`, "Customize"],
  [`/heinzel/${helmi}?open=job-day&inside=now`, "Customize"],
  [`/heinzel/${helmi}?contract-chat=c1`, "Done"],
  [`/heinzel/${helmi}?connected-chat=c1`, "Done"],
])("leads %s to %s", async (at, tab) => {
  show(at);
  expect(await screen.findByRole("tab", { name: tab })).toHaveAttribute("aria-selected", "true");
  expect(size()).toBe("page");
});

it.each([
  ["ai", /thinks with|no AI to think with/],
  ["use", /asks before looking|may look at/],
  ["cost", /cost/],
])("opens the line %s that an address names", async (what, line) => {
  show(openPath(helmi, what));
  expect(await press(line)).toHaveAttribute("aria-expanded", "true");
});

it("shows of a retired Heinzel only what it did, without tabs, and the press that brings it back", async () => {
  show(insidePath(helmi, "now"), { state: "retired", chat: false });
  expect(await screen.findByText("Helmi is retired. Everything Helmi did is still here.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Bring Helmi back" })).toBeEnabled();
  expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  expect(await press(/^For programmers/)).toBeInTheDocument();
});

it("leaves that press to the chat of a retired one, where that stands beside it", async () => {
  show(insidePath(helmi, "now"), { state: "retired" });
  expect(await press(/^For programmers/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Bring Helmi back" })).not.toBeInTheDocument();
});

it("is always about the Heinzel of the chat: whoever opens another one takes the chat along, and back", async () => {
  const user = show(`/heinzel/${helmi}?chat=${helmi}`);
  await user.click(await screen.findByRole("tab", { name: "Crew" }));
  await act(() => router.navigate(`/heinzel/${fritz}?chat=${helmi}`));
  await waitFor(() => expect(new URLSearchParams(router.state.location.search).get("chat")).toBeNull());
  expect(await screen.findByRole("heading", { name: "Inside Fritz" })).toBeInTheDocument();
  await act(() => router.navigate(`/heinzel/${fritz}?chat=${helmi}&inside=done`));
  await waitFor(() => expect(router.state.location.pathname).toBe(`/heinzel/${helmi}`));
  expect(await screen.findByRole("heading", { name: "Inside Helmi" })).toBeInTheDocument();
  expect(selected(), "the tab goes along").toBe("Done");
});

it("offers the way to the chat where that is closed, and no size where only one of them fits", async () => {
  const user = show(`/heinzel/${helmi}`, { chat: false });
  const head = within(document.body);
  expect(await head.findByRole("button", { name: "Write to Helmi" })).toBeInTheDocument();
  await user.click(await press("Put it beside the chat"));
  expect(new URLSearchParams(router.state.location.search).get("chat")).toBe(helmi);
});

it("says 'To the chat' on a phone", async () => {
  show(`/heinzel/${helmi}`, { chat: false, beside: false });
  expect(await press("To the chat")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Put it beside the chat" })).not.toBeInTheDocument();
});
