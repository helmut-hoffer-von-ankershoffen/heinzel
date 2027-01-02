import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { keys } from "@/api/keys";
import { FIXTURES } from "@/calendar/fixtures";
import { doctorCards, eventCards, jobCards, type TodayCard } from "@/chat/today";
import { assertActionStructure } from "@/components/PaneActions";
import { base } from "@/test/chat";
import { doctor } from "@/test/fixtures";
import { ownComputer } from "@/test/ownComputer";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

beforeEach(ownComputer);
afterEach(() => {
  sessionStorage.clear();
  localStorage.clear();
});

const [doctorCard] = doctorCards(doctor) as [TodayCard];

describe("Home", () => {
  // c2s.4: behind the setup wizard a warn-tone Doctor card waits; a down one and other cards stay.
  const degraded = (count: number) => ({
    status: "degraded" as const,
    headline: {
      title: "Your AI isn't signed in",
      detail: "Sign in under Settings, AI. 10 more in Doctor.",
      next_step: "Sign in under Settings, AI.",
      calm: false,
      fresh: false,
    },
    checks: {
      "system.doctor": Array.from({ length: count }, (_, n) => ({
        name: `check${n}`,
        status: "degraded" as const,
        detail: "not set up yet",
        fix: "Run `hz setup`",
      })),
    },
  });
  const failedJob = {
    job: "workflow:me-weekly",
    catch_up: "skip",
    last_as_of: null,
    last_disposition: "failed",
    next_run: null,
    problem: "the tracker refused",
    retries: 0,
    schedule: "0 9 * * 1",
    scope: "user",
  };
  const doctorNotice = (id: string, title: string, key: string) => {
    const now = new Date().toISOString();
    return {
      id,
      kind: "doctor",
      title,
      body: "Doctor found something",
      route: "/doctor",
      command: "hz system doctor",
      key,
      urgent: false,
      at: now,
      due: now,
      popup: true,
      held: null,
      delivered_by: null,
      delivered_at: null,
    };
  };

  it("renders a comparison only for a Heinzel job notice and retains its explanation", async () => {
    const body = "CPU 92 °C · Limit 74 °C. Fan at 64%.";
    const notices = [
      { kind: "heinzel", key: "heinzel-job:sample" },
      { kind: "heinzel", key: "another" },
      { kind: "draft", key: "heinzel-job:sample" },
    ].map(({ kind, key }, n) => ({ ...doctorNotice(String(n), `Report ${n}`, key), kind, body }));
    mockApi({ ...base, "/api/system/notify/list": { notices } });
    renderAt("/");
    for (const [n] of notices.entries()) {
      const heading = await screen.findByRole("heading", { name: `Report ${n}` });
      const card = within(heading.closest("li") as HTMLElement);
      if (n === 0) {
        expect(card.getByRole("time")).toHaveAttribute("datetime", notices[n]?.at);
        expect(card.getAllByRole("definition").map((row) => row.textContent)).toEqual(["92 °C", "74 °C"]);
        expect(card.getByText("Fan at 64%.")).toBeVisible();
      } else {
        expect(card.queryByRole("definition")).toBeNull();
      }
    }
  });

  it("hides a warn Doctor card with 11 findings while setup is open, and brings it back on close", async () => {
    const { calls } = mockApi({
      ...base,
      "/api/system/doctor": degraded(11),
      "/api/system/daemon/jobs": [failedJob],
    });
    const user = userEvent.setup();
    renderAt("/?onboarding");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await waitFor(() => expect(calls.some((call) => new URL(call.url).pathname === "/api/system/doctor")).toBe(true));
    // Every other card stays.
    expect(await screen.findByRole("heading", { name: "A run failed: workflow:me-weekly" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Your AI isn't signed in" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Close setup" }));
    const card = (await screen.findByRole("heading", { name: "Your AI isn't signed in" })).closest("li") as HTMLElement;
    expect(within(card).getByText("Sign in under Settings, AI. 10 more checks.")).toBeInTheDocument();
  });

  it("keeps a down Doctor card visible while setup is open", async () => {
    mockApi({
      ...base,
      "/api/system/doctor": {
        status: "down",
        checks: { "system.doctor": [{ name: "disk", status: "down", detail: "full", fix: "" }] },
        headline: { title: "The disk is full", detail: "Doctor shows what it found.", calm: false, fresh: false },
      },
    });
    renderAt("/?onboarding");
    await screen.findByRole("dialog", { name: "Set up hz" });
    expect(await screen.findByRole("heading", { name: "The disk is full" })).toBeInTheDocument();
  });

  it("starts the grid with the meeting tile, which opens the sidebar and goes away while it is open", async () => {
    mockApi({ ...base, "/api/org/meetings": FIXTURES["now-on-time-then"] });
    const user = userEvent.setup();
    renderAt("/");
    const tile = (await screen.findByRole("region", { name: /^Now/ })).closest("li") as HTMLElement;
    expect(tile.parentElement?.firstElementChild).toBe(tile);
    const open = within(tile).getByRole("button", { name: "Open calendar" });
    // The calendar is the tile's page: it opens from the corner, as on every card with a page (bead mkzdb).
    expect(open.closest("[data-pane-chrome]")).not.toBeNull();
    await user.click(open);
    expect(await screen.findByRole("region", { name: "Calendar" })).toBeInTheDocument();
    expect(document.querySelector('[data-widget="meeting-tile"]')).toBeNull();
  });

  it("remembers the meeting tile width without a second calendar read or changing private details", async () => {
    const cards = FIXTURES["private-event"];
    if (!cards?.first) throw new Error("Missing private meeting fixture");
    const { calls } = mockApi({
      ...base,
      "/api/org/meetings": {
        ...cards,
        timezone: "America/New_York",
        first: { ...cards.first, event: { ...cards.first.event, description: "Private fixture notes" } },
      },
    });
    const first = renderAt("/");
    const notice = await screen.findByRole("heading", { name: "Private appointment" });
    const tile = notice.closest("li") as HTMLElement;
    expect(tile).toHaveAttribute("data-size", "small");
    expect(within(tile).getByText(/09:00 – 10:00/)).toBeInTheDocument();
    expect(within(tile).getByText("Private")).toBeInTheDocument();
    expect(within(tile).queryByText("Private fixture notes")).not.toBeInTheDocument();
    const reads = () => calls.filter(({ url }) => new URL(url).pathname === "/api/org/meetings").length;
    expect(reads()).toBe(1);

    const user = userEvent.setup();
    const width = within(tile).getByRole("button", { name: "Use two columns for Calendar" });
    await user.click(width);
    expect(width).toHaveAttribute("aria-pressed", "true");
    expect(tile).toHaveAttribute("data-size", "medium");
    expect(tile).toHaveClass("@[31rem]:col-span-2");
    expect(document.querySelectorAll('[data-widget="meeting-tile"]')).toHaveLength(1);
    expect(within(tile).getByRole("heading", { name: "Private appointment" })).toBe(notice);
    expect(within(tile).queryByText("Private fixture notes")).not.toBeInTheDocument();
    expect(reads()).toBe(1);

    first.unmount();
    renderAt("/");
    const restored = (await screen.findByRole("heading", { name: "Private appointment" })).closest("li") as HTMLElement;
    expect(restored).toHaveAttribute("data-size", "medium");
    const control = within(restored).getByRole("button", { name: "Use two columns for Calendar" });
    await user.click(control);
    expect(control).toHaveAttribute("aria-pressed", "false");
    expect(restored).toHaveAttribute("data-size", "small");
  });

  it("keeps a medium calendar marked offline and drops its titles once the read is refused", async () => {
    let status = 200;
    mockApi({
      ...base,
      "/api/org/meetings": () => (status === 200 ? FIXTURES.next : new Response(null, { status })),
    });
    const { client } = renderAt("/");
    const tile = (await screen.findByRole("heading", { name: "Quarterly planning" })).closest("li") as HTMLElement;
    await userEvent.setup().click(within(tile).getByRole("button", { name: "Use two columns for Calendar" }));
    expect(within(tile).getAllByRole("button", { name: "Join" })).toHaveLength(2);
    const refresh = () => act(() => client.refetchQueries({ queryKey: keys.org.meetings }));

    status = 503;
    await refresh();
    expect(await within(tile).findByText(/^Offline · as of /)).toBeInTheDocument();
    expect(within(tile).getByRole("heading", { name: "Quarterly planning" })).toBeInTheDocument();
    expect(within(tile).queryByRole("button", { name: "Join" })).not.toBeInTheDocument();
    expect(tile).toHaveAttribute("data-size", "medium");

    status = 403;
    await refresh();
    await waitFor(() => expect(tile).not.toBeInTheDocument());
    expect(screen.queryByRole("heading", { name: "Quarterly planning" })).not.toBeInTheDocument();
  });

  it("says that the calendar could not be read, and stays quiet when none is connected", async () => {
    let problem = "Work: The calendar sign-in has expired. Sign in again.";
    mockApi({ ...base, "/api/org/meetings": () => ({ ...FIXTURES.nothing, problem }) });
    const { unmount } = renderAt("/");
    const tile = (await screen.findByRole("heading", { name: "Your calendar could not be read" })).closest("li");
    expect(within(tile as HTMLElement).getByRole("button", { name: "Open calendar" })).toBeInTheDocument();
    unmount();
    problem = "No calendar connected (calendar: no adapter bound).";
    renderAt("/");
    await screen.findByRole("heading", { level: 1, hidden: true });
    expect(document.querySelector('[data-widget="meeting-tile"]')).toBeNull();
  });

  it("leaves the tile out when there is no meeting", async () => {
    mockApi({ ...base, "/api/org/meetings": FIXTURES.nothing });
    renderAt("/");
    await screen.findByRole("heading", { level: 1, hidden: true });
    expect(document.querySelector('[data-widget="meeting-tile"]')).toBeNull();
  });

  it("does not say that nothing needs you beside a calendar that asks for a sign-in", async () => {
    const problem = "fictional is not signed in. Sign in again: hz setup fictional.";
    mockApi({ ...base, "/api/org/meetings": { ...FIXTURES.nothing, problem } });
    renderAt("/");
    expect(await screen.findByText("Your calendar could not be read")).toBeVisible();
    await waitFor(() => expect(screen.queryByText("Loading…")).not.toBeInTheDocument());
    expect(screen.queryByText(/^Nothing needs you/)).not.toBeInTheDocument();
  });

  it("shows one card for one ended sign-in: the calendar's own, not the doctor's beside it", async () => {
    const report = degraded(1);
    const headline = { ...report.headline, title: "Fictional asks you to sign in", fresh: false, sign_in: "fictional" };
    const problem = "fictional is not signed in. Sign in again: hz setup fictional.";
    mockApi({
      ...base,
      "/api/system/doctor": { ...report, headline },
      "/api/org/meetings": { ...FIXTURES.nothing, problem },
    });
    renderAt("/");
    expect(await screen.findByText("Your calendar could not be read")).toBeVisible();
    await waitFor(() =>
      expect(screen.queryByRole("heading", { name: "Fictional asks you to sign in" })).not.toBeInTheDocument(),
    );
  });

  it("shows the warn Doctor card while setup is closed", async () => {
    mockApi({ ...base, "/api/system/doctor": degraded(11) });
    renderAt("/");
    expect(await screen.findByRole("heading", { name: "Your AI isn't signed in" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument();
  });

  it("keeps an earlier dismissal of the Doctor card after setup closes", async () => {
    const report = degraded(11);
    const [card] = doctorCards(report) as [TodayCard];
    localStorage.setItem("hz.today.dismissed", JSON.stringify([card.id]));
    mockApi({ ...base, "/api/system/doctor": report, "/api/system/daemon/jobs": [failedJob] });
    const user = userEvent.setup();
    renderAt("/?onboarding");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    await user.click(within(dialog).getByRole("button", { name: "Close setup" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Set up hz" })).not.toBeInTheDocument());
    expect(await screen.findByRole("heading", { name: "A run failed: workflow:me-weekly" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Your AI isn't signed in" })).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("hz.today.dismissed") ?? "[]")).toEqual([card.id]);
  });

  it("defers warn Doctor notices behind setup but keeps a down one and the notification center", async () => {
    mockApi({
      ...base,
      // A report of its own would say what is wrong now, instead of the notices (useToday.test.tsx).
      "/api/system/doctor": { status: 503, body: { error: "busy" } },
      "/api/system/notify/list": {
        notices: [
          doctorNotice("setup-profile", "Profile needs attention", "doctor:degraded:org: profile"),
          doctorNotice("disk-doctor", "Storage is down", "doctor:down:system.disk: storage"),
        ],
        waiting: 0,
        native: "",
      },
    });
    const user = userEvent.setup();
    renderAt("/?onboarding");
    const dialog = await screen.findByRole("dialog", { name: "Set up hz" });
    expect(await screen.findByRole("heading", { name: "Storage is down" })).toBeInTheDocument();
    await screen.findByText("Profile needs attention"); // The notification center still lists it.
    expect(screen.queryByRole("heading", { name: "Profile needs attention" })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Close setup" }));
    expect(await screen.findByRole("heading", { name: "Profile needs attention" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Storage is down" })).toBeInTheDocument();
  });

  it("has Today on top and one chat beside it, with a Heinzel: the first start while there is none", async () => {
    mockApi(base);
    const { container } = renderAt("/");
    expect(await screen.findByRole("heading", { name: "Today" })).toBeInTheDocument();
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await chat.findByRole("textbox", { name: /What should .+ do for you\?$/ })).toBeInTheDocument();
    // No general chat: no composer without a Heinzel, and no second chat.
    expect(screen.queryByLabelText("Your message")).not.toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Ask" })).not.toBeInTheDocument();
    await screen.findByRole("heading", { name: doctorCard.title });
    await expectAccessible(container);
  });

  it("keeps Today's heading for screen readers only, since the header already says Today", async () => {
    mockApi(base);
    renderAt("/");
    const heading = await screen.findByRole("heading", { level: 1, name: "Today" });
    expect(heading).toHaveClass("sr-only");
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("region", { name: "Today" })).toBeInTheDocument();
  });

  it("gives the main region no focus ring of its own, leaving controls their ring", async () => {
    mockApi(base);
    renderAt("/");
    const main = await screen.findByRole("main");
    expect(main).toHaveAttribute("data-focus-ring", "parent");
    expect(main).toHaveClass("outline-none");
    expect(await screen.findByRole("link", { name: "Open" })).not.toHaveAttribute("data-focus-ring");
  });

  it("asks the default Heinzel about a card: Ask <Name> types the question into its composer, never sends it", async () => {
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    const { calls } = mockApi({
      ...base,
      "/api/heinzel/sessions": {
        sessions: [
          { session_id: helmi, name: "Helmi", state: "awake", last_seq: 1, updated_at: "2026-11-14T09:00:00Z" },
        ],
      },
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
    });
    const user = userEvent.setup();
    renderAt("/");
    const card = (await screen.findByRole("heading", { name: doctorCard.title })).closest("li") as HTMLElement;
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    const composer = (await chat.findByLabelText("Message Helmi")) as HTMLTextAreaElement;
    await user.type(composer, "Earlier words");
    await user.click(await within(card).findByRole("button", { name: "Ask Helmi" }));
    // The chat now links the default Heinzel (`?chat=`), so its composer is shown afresh: read it again.
    const asked = () => chat.getByLabelText("Message Helmi") as HTMLTextAreaElement;
    await waitFor(() =>
      expect(asked().value).toMatch(
        /^Earlier words\n\nOn my Today page the card “Your profile isn't complete” says: Finish it/,
      ),
    );
    await waitFor(() => expect(asked()).toHaveFocus());
    const saved = JSON.parse(localStorage.getItem(`hz.durable.composer.${helmi}`) ?? "{}");
    expect(saved.text).toBe(asked().value);
    // Typed, not sent: no message goes to the Heinzel.
    expect(calls.some((request) => request.method === "POST" && /\/heinzel\/(chat|message)/.test(request.url))).toBe(
      false,
    );
    assertActionStructure(card);
  });

  it("offers no Ask while no Heinzel is named yet", async () => {
    mockApi(base);
    renderAt("/");
    const card = (await screen.findByRole("heading", { name: doctorCard.title })).closest("li") as HTMLElement;
    expect(within(card).queryByRole("button", { name: /^Ask/ })).not.toBeInTheDocument();
  });

  it("leads with Open and dismisses from the corner; there is no general chat to ask in", async () => {
    mockApi(base);
    renderAt("/");
    const card = (await screen.findByRole("heading", { name: doctorCard.title })).closest("li") as HTMLElement;
    expect(within(card).queryByRole("button", { name: "Ask about it" })).not.toBeInTheDocument();
    const open = within(card).getByRole("link", { name: "Open" });
    expect(open).toHaveTextContent("Open");
    const dismiss = within(card).getByRole("button", { name: /^Dismiss/ });
    expect(dismiss.closest("[data-pane-chrome]")).not.toBeNull();
    expect(dismiss).toHaveTextContent("");
    assertActionStructure(card);
  });

  it("shows what needs you as cards that open their screen", async () => {
    mockApi(base);
    renderAt("/");
    const card = (await screen.findByRole("heading", { name: doctorCard.title })).closest("li") as HTMLElement;
    expect(within(card).getByText(doctorCard.detail)).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Open" })).toHaveAttribute("href", "/doctor");
  });

  it("teases the unread notifications: a count, the latest few and a link to all of them", async () => {
    const notice = (n: number) => ({
      id: `20261025T10000${n}000000Z-abc${n}`,
      kind: "failed",
      title: `Run ${n} failed`,
      body: "",
      route: `/runs/${n}`,
      command: "hz system doctor",
      key: `failed:${n}`,
      urgent: false,
      at: "2026-10-25T10:00:00Z",
      due: "2026-10-25T10:00:00Z",
      popup: true,
      held: null,
      delivered_by: null,
      delivered_at: null,
    });
    mockApi({ ...base, "/api/system/notify/list": { notices: [1, 2, 3, 4].map(notice), waiting: 0, native: "" } });
    const { container } = renderAt("/");
    const card = (await screen.findByRole("heading", { name: /^Notifications.*unread$/ })).closest("li") as HTMLElement;
    expect(within(card).getByText("4 unread")).toBeInTheDocument();
    expect(within(card).getAllByRole("link", { name: /^Run \d failed/ })).toHaveLength(3);
    const all = within(card).getByRole("link", { name: "All notifications" });
    expect(all).toHaveAttribute("href", "/?panel=notifications");
    // Its page opens from the corner, as on every card with a page (bead mkzdb).
    expect(all.closest("[data-pane-chrome]")).not.toBeNull();
    expect(all).toHaveAttribute("data-widget-open");
    assertActionStructure(card);
    await expectAccessible(container);
  });

  it("teases a repeated notice once", async () => {
    const notice = (n: number) => ({
      id: `20261025T10000${n}000000Z-abc${n}`,
      kind: "test",
      title: "Notifications work",
      body: "",
      route: "/",
      command: "hz system notify test",
      key: `test:${n}`,
      urgent: false,
      at: "2026-10-25T10:00:00Z",
      due: "2026-10-25T10:00:00Z",
      popup: true,
      held: null,
      delivered_by: null,
      delivered_at: null,
    });
    mockApi({ ...base, "/api/system/notify/list": { notices: [1, 2, 3].map(notice), waiting: 0, native: "" } });
    renderAt("/");
    const card = (await screen.findByRole("heading", { name: /^Notifications.*unread$/ })).closest("li") as HTMLElement;
    expect(within(card).getByText("3 unread")).toBeInTheDocument();
    expect(within(card).getAllByText("Notifications work")).toHaveLength(1);
  });

  it("shows no notifications card when nothing is unread", async () => {
    mockApi({ ...base, "/api/system/notify/list": { notices: [], waiting: 0, native: "" } });
    renderAt("/");
    await screen.findByRole("heading", { name: "Today" });
    expect(screen.queryByRole("heading", { name: /^Notifications.*unread$/ })).not.toBeInTheDocument();
  });

  it("dismisses a card until what it says changes", async () => {
    mockApi(base);
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await screen.findByRole("button", { name: `Dismiss ${doctorCard.title}` }));
    expect(screen.queryByRole("heading", { name: doctorCard.title })).not.toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("hz.today.dismissed") ?? "[]")).toEqual([doctorCard.id]);
    expect(doctorCards({ ...doctor, status: "down" })[0]?.id).not.toBe(doctorCard.id);
  });

  it("focuses the card a notification links to", async () => {
    mockApi(base);
    renderAt(`/?card=${encodeURIComponent(doctorCard.id)}`);
    const card = (await screen.findByRole("heading", { name: doctorCard.title })).closest("li") as HTMLElement;
    expect(card).toHaveAttribute("aria-current", "true");
  });

  it("is quiet when nothing needs you", async () => {
    mockApi({ ...base, "/api/system/doctor": { status: "up", checks: {} } });
    renderAt("/");
    expect(await screen.findByText(/Nothing needs you right now/)).toBeInTheDocument();
  });
});

describe("Today's notices", () => {
  const notice = {
    id: "20261024T0900-ab12",
    kind: "failed" as const,
    title: "The weekly digest failed",
    body: "The tracker refused the token.",
    route: "/contracts",
    command: "hz heinzel list",
    key: "weekly",
    urgent: false,
    at: new Date().toISOString(),
    due: new Date().toISOString(),
    popup: true,
    with_sound: false,
    person_only: false,
  };
  const list = { notices: [notice], waiting: 0, native: "macOS notifications" };

  it("shows the day's notices as cards that open their screen", async () => {
    mockApi({ ...base, "/api/system/notify/list": list });
    renderAt(`/?card=${encodeURIComponent(`event:${notice.id}`)}`);
    const card = (await screen.findByRole("heading", { name: notice.title })).closest("li") as HTMLElement;
    expect(card).toHaveAttribute("aria-current", "true");
    expect(within(card).getByRole("link", { name: "Open" })).toHaveAttribute("href", "/contracts");
  });

  it("shows a whole notice in place, including line breaks and unbroken words", async () => {
    const body = ["First line", "Second line", "Third line", "x".repeat(90)].join("\n");
    mockApi({ ...base, "/api/system/notify/list": { ...list, notices: [{ ...notice, body }] } });
    renderAt("/");
    const card = (await screen.findByRole("heading", { name: notice.title })).closest("li") as HTMLElement;
    const text = within(card).getByText(body.replaceAll("\n", " "));
    expect(text.textContent).toBe(body);
    expect(text).toHaveClass("whitespace-pre-line", "[overflow-wrap:anywhere]");
    expect(text.className).not.toMatch(/truncate|line-clamp|nowrap/);
  });

  it("leaves out notices older than a day", () => {
    const old = { ...notice, at: new Date(Date.now() - 2 * 86_400_000).toISOString() };
    expect(eventCards({ ...list, notices: [old] })).toEqual([]);
  });
});

describe("Today's cards", () => {
  it("names a failed run with its problem", () => {
    const [card] = jobCards([
      {
        job: "workflow:me-weekly",
        catch_up: "skip",
        last_as_of: null,
        last_disposition: "failed",
        next_run: null,
        problem: "the tracker refused",
        retries: 0,
        schedule: "0 9 * * 1",
        scope: "user",
      } as never,
    ]);
    expect(card?.title).toBe("A run failed: workflow:me-weekly");
    expect(card?.detail).toBe("the tracker refused");
  });
});
