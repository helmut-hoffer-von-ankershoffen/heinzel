import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { expectAccessible, mockApi } from "@/test/render";
import { FIXTURES, NAMES } from "./fixtures";
import { MeetingCards, type Variant } from "./MeetingCards";

const VARIANTS: Variant[] = ["window", "sidebar", "compact", "tile"];

function show(name: string, variant: Variant = "sidebar", extra: Record<string, unknown> = {}) {
  const answer = { ...FIXTURES[name], ...extra };
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(answer.now as string));
  const api = mockApi({ "/api/org/meetings": answer });
  const view = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MeetingCards variant={variant} />
    </QueryClientProvider>,
  );
  return { ...api, ...view };
}

beforeEach(() => sessionStorage.setItem("hz.token", "test"));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("every fixture in every variant", () => {
  for (const name of NAMES)
    for (const variant of VARIANTS)
      it(`${name} as ${variant} is accessible`, async () => {
        const { container } = show(name, variant);
        await waitFor(() => expect(container.querySelector("[data-variant]")).not.toBeNull());
        await expectAccessible(container);
      });
});

it("draws NOW with room and place first, a Join, the late action and the time", async () => {
  show("now-late-then-back-to-back");
  const card = await screen.findByRole("region", { name: /you are late/ });
  const text = card.textContent ?? "";
  expect(text.indexOf("Quarterly planning")).toBeLessThan(text.indexOf("Spree, 4th floor"));
  expect(text.indexOf("Spree, 4th floor")).toBeLessThan(text.indexOf("Main street 1, Springfield"));
  expect(text.indexOf("Main street 1")).toBeLessThan(text.indexOf("Join"));
  expect(text.indexOf("Join")).toBeLessThan(text.indexOf("On my way"));
  expect(text.indexOf("On my way")).toBeLessThan(text.indexOf("Running late…"));
  expect(within(card).getByText("The next one starts when this ends.")).toBeInTheDocument();
  expect(within(card).getByText("6 guests · 3 accepted · 1 declined")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Then · right after this" })).toBeInTheDocument();
});

it("opens the guest groups with Show, names the owner first and caps the names at eight", async () => {
  const user = userEvent.setup();
  const many = structuredClone(FIXTURES["now-on-time-then"]);
  const first = many?.first as { guests: { accepted: string[] } };
  first.guests.accepted = ["You", ...Array.from({ length: 11 }, (_, index) => `Guest ${index + 1}`)];
  show("now-on-time-then", "sidebar", many as unknown as Record<string, unknown>);
  const card = await screen.findByRole("region", { name: /^Now/ });
  expect(within(card).queryByText(/^Accepted/)).not.toBeInTheDocument();
  await user.click(within(card).getByRole("button", { name: "Show" }));
  const accepted = within(card).getByText("Accepted (12)").nextSibling;
  expect(accepted?.textContent?.startsWith("You, Guest 1,")).toBe(true);
  expect(accepted?.textContent).toContain("Guest 7, +4 more");
  expect(accepted?.textContent).not.toContain("Guest 8");
});

it("opens THEN to its full form and folds it again", async () => {
  const user = userEvent.setup();
  show("now-on-time-then");
  const then = await screen.findByRole("region", { name: /^Then/ });
  await user.click(within(then).getByRole("button", { name: /^Open (?!in )/ }));
  expect(within(then).getByRole("button", { name: "Show less" })).toBeInTheDocument();
  await user.click(within(then).getByRole("button", { name: "Show less" }));
  expect(within(then).queryByRole("button", { name: "Show less" })).not.toBeInTheDocument();
});

it("leaves out the rows an old connector does not know, and says the notes of a private event are private", async () => {
  const { unmount } = show("old-connector");
  const card = await screen.findByRole("region", { name: /^Next/ });
  for (const term of ["Room", "Notes", "Accepted (1)"]) expect(within(card).queryByText(term)).not.toBeInTheDocument();
  unmount();
  show("private-event");
  const secret = await screen.findByRole("region", { name: /^Next/ });
  expect(within(secret).getByText("Private")).toBeInTheDocument();
  expect(within(secret).getByText("Notes are private.")).toBeInTheDocument();
});

it("says there is nothing, or what is wrong with the calendar", async () => {
  const { unmount } = show("nothing");
  expect(await screen.findByText("Nothing until the end of tomorrow.")).toBeInTheDocument();
  unmount();
  const since = Date.parse((FIXTURES.nothing as { now: string }).now) / 1000 - 3600;
  for (const [unread, line] of [
    [{ since, every: true }, /^Can't read your calendar since \d\d:\d\d\.$/],
    [{ since: since - 86_400, every: false }, /^Can't read one of your calendars since .+ \d\d:\d\d\.$/],
    [{ since: null, every: false }, "Can't read one of your calendars."],
  ] as const) {
    const shown = show("nothing", "sidebar", { unread });
    expect(await screen.findByText(line)).toBeInTheDocument();
    expect(screen.queryByText("Nothing until the end of tomorrow.")).not.toBeInTheDocument();
    await expectAccessible(shown.container);
    shown.unmount();
  }
  const beside = show("next", "sidebar", { unread: { since, every: false } });
  expect(await screen.findByText(/^Can't read one of your calendars since/)).toBeInTheDocument();
  expect(screen.getByRole("region", { name: /^Next/ })).toBeInTheDocument();
  await expectAccessible(beside.container);
  beside.unmount();
  show("problem", "window");
  expect(await screen.findByText("Open Heinzel to connect your calendar")).toBeInTheDocument();
});

const row = (region: HTMLElement) =>
  [...region.querySelectorAll("[data-meeting-acts] > button, [data-meeting-acts] > span")].map(
    (item) => item.textContent || item.getAttribute("aria-label"),
  );

it("puts the running meeting's acts on its card, the next one's on the next card, in the server's order", async () => {
  const { unmount } = show("ended-extend");
  expect(row(await screen.findByRole("region", { name: /^Ended/ }))).toEqual(["End meeting", "Extend…"]);
  unmount();
  show("ended-follow-up");
  expect(row(await screen.findByRole("region", { name: /^Next/ }))).toEqual([
    "Join",
    "On my way",
    "Running late…",
    "More",
  ]);
});

it("fills exactly one button and shows what is behind More on a click", async () => {
  const user = userEvent.setup();
  show("ended-follow-up");
  const next = await screen.findByRole("region", { name: /^Next/ });
  expect(next.querySelectorAll("[data-meeting-acts] .bg-foreground")).toHaveLength(1);
  expect(within(next).queryByRole("button", { name: "Decline…" })).not.toBeInTheDocument();
  await user.click(within(next).getByRole("button", { name: "More" }));
  expect(within(next).getByRole("button", { name: "Decline…" })).toBeInTheDocument();
});

it("leaves out an act a newer server names with a word it has no text for", async () => {
  const answer = structuredClone(FIXTURES["ended-follow-up"]) as unknown as { first: { choices: { word: string }[] } };
  (answer.first.choices[1] as { word: string }).word = "teleport";
  show("ended-follow-up", "sidebar", answer as unknown as Record<string, unknown>);
  expect(row(await screen.findByRole("region", { name: /^Next/ }))).toEqual(["Join", "Running late…", "More"]);
});

it("opens the join link in a new tab without an opener", async () => {
  const open = vi.fn();
  vi.stubGlobal("open", open);
  const user = userEvent.setup();
  show("now-on-time-then");
  await user.click((await screen.findAllByRole("button", { name: /^Join/ }))[0] as HTMLElement);
  expect(open).toHaveBeenCalledWith(expect.stringMatching(/^https:/), "_blank", "noopener,noreferrer");
});

describe("the countdown's actions", () => {
  const body = (request: Request) => request.clone().json() as Promise<{ body: string }>;

  it("drafts a message for the organizer, shows it, and sends it only on approval", async () => {
    const user = userEvent.setup();
    const acts: unknown[] = [];
    const draft = { id: "d-0123456789ab", to: "mira@example.com", subject: "Late", text: "Running 5 min late." };
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["now-late-then-back-to-back"]?.now as string));
    mockApi({
      "/api/org/meetings": FIXTURES["now-late-then-back-to-back"],
      "/api/org/attention-web-act": async (request: Request) => {
        const sent = JSON.parse((await body(request)).body) as { act: string };
        acts.push(sent);
        return Response.json(
          sent.act === "approve"
            ? { status: 200, body: { object: { rev: 1 } } }
            : { status: 200, body: { draft, object: { rev: 0 } } },
        );
      },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "Running late…" }));
    const message = await screen.findByRole("group", { name: "Message to mira@example.com" });
    expect(within(message).getByText("Running 5 min late.")).toBeInTheDocument();
    expect(acts).toEqual([{ id: expect.any(String), rev: 0, act: "late", minutes: 5 }]);
    await user.click(within(message).getByRole("button", { name: "Send" }));
    await waitFor(() => expect(acts).toHaveLength(2));
    expect(acts[1]).toEqual({ id: expect.any(String), rev: 0, act: "approve", draft: "d-0123456789ab" });
    await waitFor(() => expect(screen.queryByRole("group", { name: /^Message to/ })).not.toBeInTheDocument());
  });

  it("sends nothing when the message is put away with Not now", async () => {
    const user = userEvent.setup();
    const acts: string[] = [];
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["now-late-then-back-to-back"]?.now as string));
    mockApi({
      "/api/org/meetings": FIXTURES["now-late-then-back-to-back"],
      "/api/org/attention-web-act": async (request: Request) => {
        acts.push((JSON.parse((await body(request)).body) as { act: string }).act);
        return Response.json({
          status: 200,
          body: { draft: { id: "d-0123456789ab", to: "m@x.test", text: "Late" }, object: { rev: 0 } },
        });
      },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "Running late…" }));
    await user.click(await screen.findByRole("button", { name: "Not now" }));
    expect(acts).toEqual(["late"]);
    expect(screen.queryByRole("group", { name: /^Message to/ })).not.toBeInTheDocument();
  });

  it("acts at once for Meeting ended, says when the meeting changed, and offers nothing offline-only", async () => {
    const user = userEvent.setup();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["ended-extend"]?.now as string));
    const { calls } = mockApi({
      "/api/org/meetings": FIXTURES["ended-extend"],
      "/api/org/attention-web-act": () => Response.json({ status: 409, body: {} }),
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "End meeting" }));
    expect(await screen.findByText("The meeting changed meanwhile. Look again.")).toBeInTheDocument();
    const posted = calls.filter((call) => call.method === "POST");
    expect(posted).toHaveLength(1);
    const request = (await (posted[0] as Request).clone().json()) as { body: string };
    expect(JSON.parse(request.body)).toMatchObject({ act: "ended" });
  });

  it("keeps the message when nothing was sent, says why, and approves the one that stands there now", async () => {
    const user = userEvent.setup();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["now-late-then-back-to-back"]?.now as string));
    const draft = (id: string, text: string) => ({ id, to: "a guest", text });
    const why = "This changed since you saw it. Nothing was sent yet. Look again.";
    const blind = "Your calendar can't be read right now. Nothing was sent or changed. Try again.";
    const answers = [
      { status: 200, body: { draft: draft("d-1", "Five minutes late"), object: { id: "one", rev: 0 } } },
      { status: 503, body: { v: 1, error: blind } },
      { status: 502, body: { draft: draft("d-2", "Three minutes late"), object: { id: "two", rev: 4 }, error: why } },
      { status: 200, body: { sent: true, object: { id: "two", rev: 5 } } },
    ];
    const asked: Record<string, unknown>[] = [];
    mockApi({
      "/api/org/meetings": FIXTURES["now-late-then-back-to-back"],
      "/api/org/attention-web-act": async (request: Request) => {
        asked.push(JSON.parse(((await request.json()) as { body: string }).body));
        return Response.json(answers[asked.length - 1]);
      },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "Running late…" }));
    await user.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByText(blind)).toBeInTheDocument();
    expect(screen.getByText("Five minutes late")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(why)).toBeInTheDocument();
    expect(screen.getByText("Three minutes late")).toBeInTheDocument();
    expect(screen.queryByText("Five minutes late")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(asked.slice(1).map(({ act, draft, id, rev }) => [act, draft, rev, id === "two"])).toEqual([
      ["approve", "d-1", expect.any(Number), false],
      ["approve", "d-1", expect.any(Number), false],
      ["approve", "d-2", 4, true],
    ]);
  });

  it("holds a stay-longer to the line above its button, and shows the message when it would do something else", async () => {
    const user = userEvent.setup();
    vi.useFakeTimers({ toFake: ["Date"] });
    const cards = structuredClone(FIXTURES["ended-extend"]) as unknown as {
      now: string;
      first: { choices: { act: string; tells: boolean }[] };
      countdown: { prices: Record<string, unknown>[] };
    };
    vi.setSystemTime(new Date(cards.now));
    const longer = cards.first.choices.find((choice) => choice.act === "extend");
    if (longer) longer.tells = false;
    cards.countdown.prices = [5, 10, 15].map((minutes) => ({
      ...cards.countdown.prices[0],
      ...{ minutes, says: `Slack, to Ada: ${minutes} min late`, until: 1000 + minutes, key: `key-${minutes}` },
    }));
    const why = "This changed since you saw it. Nothing was sent yet. Look again.";
    const draft = { id: "d-1", to: "others", text: "Slack, to Bo: 10 min late" };
    const answers = [
      { status: 502, body: { draft, object: { id: "one", rev: 4 }, error: why, sent: false } },
      { status: 502, body: { draft, object: { id: "one", rev: 4 }, error: why, sent: false } },
      { status: 200, body: { sent: true, object: { id: "one", rev: 5 } } },
    ];
    const asked: Record<string, unknown>[] = [];
    mockApi({
      "/api/org/meetings": cards,
      "/api/org/attention-web-act": async (request: Request) => {
        asked.push(JSON.parse(((await request.json()) as { body: string }).body));
        return Response.json(answers[asked.length - 1]);
      },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: /Extend|Stay longer/ }));
    expect(await screen.findByText(/Slack, to Ada: 5 min late/)).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "10" }));
    await user.click(screen.getByRole("button", { name: "Extend" }));
    expect(await screen.findByText(why)).toBeInTheDocument();
    expect(screen.getByText("Slack, to Bo: 10 min late")).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "15" }));
    expect(asked, "choosing other minutes sends nothing").toHaveLength(1);
    expect(await screen.findByText(/Slack, to Ada: 15 min late/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Extend" }));
    await user.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByText("Done.")).toBeInTheDocument();
    expect(asked).toMatchObject([
      { act: "extend", minutes: 10, until: 1010, key: "key-10" },
      { act: "extend", minutes: 15, until: 1015, key: "key-15" },
      { act: "approve", draft: "d-1", rev: 4 },
    ]);
  });

  it("names the calendar it goes without, and offers no Send for a message that may be out", async () => {
    const user = userEvent.setup();
    vi.useFakeTimers({ toFake: ["Date"] });
    const cards = structuredClone(FIXTURES["ended-extend"]) as unknown as {
      now: string;
      first: { choices: { act: string; tells: boolean }[] };
      countdown: { prices: Record<string, unknown>[] };
    };
    vi.setSystemTime(new Date(cards.now));
    const longer = cards.first.choices.find((choice) => choice.act === "extend");
    if (longer) longer.tells = false;
    const gap = 'Without the calendar "Team": it can\'t be read.';
    cards.countdown.prices = [{ ...cards.countdown.prices[0], minutes: 5, without: gap, until: 1005, key: "k" }];
    const maybe = "It may have been sent. Look in Sent before you send it again.";
    const draft = { id: "d-1", to: "others", text: "Slack, to Bo: 5 min late" };
    const answers = [
      { status: 502, body: { draft, object: { id: "one", rev: 4 }, error: "Changed.", sent: false } },
      { status: 502, body: { object: { id: "one", rev: 5 }, error: maybe, sent: null, unsure: true } },
    ];
    let asked = 0;
    mockApi({
      "/api/org/meetings": cards,
      "/api/org/attention-web-act": () => Response.json(answers[asked++]),
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: /Extend|Stay longer/ }));
    expect(await screen.findByText(gap)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Extend" }));
    await user.click(await screen.findByRole("button", { name: "Send" }));
    expect(await screen.findByText(maybe)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send" })).not.toBeInTheDocument();
  });

  it("goes with one click: no message, no question", async () => {
    const user = userEvent.setup();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["ended-follow-up"]?.now as string));
    const { calls } = mockApi({
      "/api/org/meetings": FIXTURES["ended-follow-up"],
      "/api/org/attention-web-act": () => Response.json({ status: 200, body: { object: { rev: 1 } } }),
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="window" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "On my way" }));
    expect(await screen.findByText("Done.")).toBeInTheDocument();
    const posted = calls.filter((call) => call.method === "POST");
    const sent = (await (posted[0] as Request).clone().json()) as { body: string };
    expect(JSON.parse(sent.body)).toEqual({ id: expect.any(String), rev: 0, act: "onmyway" });
    expect(posted).toHaveLength(1);
  });

  it("asks for the minutes before it extends a meeting nobody is told about", async () => {
    const user = userEvent.setup();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["ended-extend"]?.now as string));
    const { calls } = mockApi({
      "/api/org/meetings": FIXTURES["ended-extend"],
      "/api/org/attention-web-act": () => Response.json({ status: 200, body: { object: { rev: 1 } } }),
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="sidebar" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "Extend…" }));
    expect(calls.some((call) => call.method === "POST")).toBe(false);
    await user.click(
      within(screen.getByRole("group", { name: "How much longer?" })).getByRole("button", { name: "Extend" }),
    );
    const posted = await waitFor(() => {
      const found = calls.filter((call) => call.method === "POST");
      expect(found).toHaveLength(1);
      return found[0] as Request;
    });
    const sent = (await posted.clone().json()) as { body: string };
    expect(JSON.parse(sent.body)).toMatchObject({ act: "extend", minutes: 5 });
  });

  it("hands the action to the app's handler instead, when the page runs inside the app", async () => {
    const user = userEvent.setup();
    const handler = { postMessage: vi.fn() };
    vi.stubGlobal("webkit", { messageHandlers: { heinzelAttention: handler } });
    const { calls } = show("now-late-then-back-to-back");
    await user.click(await screen.findByRole("button", { name: "Running late…" }));
    expect(handler.postMessage).toHaveBeenCalledOnce();
    // With the countdown the card was drawn for: the app runs it on no other one.
    const drawn = FIXTURES["now-late-then-back-to-back"]?.countdown;
    expect(drawn?.id).toBeTruthy();
    expect(handler.postMessage).toHaveBeenCalledWith({
      type: "attention",
      act: "late",
      id: drawn?.id,
      rev: drawn?.rev,
    });
    expect(calls.some((call) => call.method === "POST")).toBe(false);
  });

  it("answers a new act through the session inside the app, so an older app needs no knowledge of it", async () => {
    const user = userEvent.setup();
    const handler = { postMessage: vi.fn() };
    vi.stubGlobal("webkit", { messageHandlers: { heinzelAttention: handler } });
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(FIXTURES["ended-follow-up"]?.now as string));
    const { calls } = mockApi({
      "/api/org/meetings": FIXTURES["ended-follow-up"],
      "/api/org/attention-web-act": () => Response.json({ status: 200, body: { object: { rev: 1 } } }),
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MeetingCards variant="window" />
      </QueryClientProvider>,
    );
    await user.click(await screen.findByRole("button", { name: "On my way" }));
    await waitFor(() => expect(handler.postMessage).toHaveBeenCalledWith({ type: "attention", act: "refresh" }));
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
  });

  it("offers nothing without the countdown, and the same row in the compact forms", async () => {
    const { unmount } = show("ended-follow-up", "compact");
    expect(row(await screen.findByRole("region", { name: /^Next/ }))).toEqual([
      "Join",
      "On my way",
      "Running late…",
      "More",
    ]);
    unmount();
    show("next", "sidebar");
    const next = await screen.findByRole("region", { name: /^Next/ });
    expect(row(next)).toEqual([]);
    expect(within(next).getByRole("button", { name: "Join" })).toBeInTheDocument();
  });
});

describe("the week in one line", () => {
  const week = { meetings: 17, in_time: 14, unknown: 2, given: 35, joined: 6, on_time: 5 };
  const line =
    "This week: 14 of 17 meetings ended in time, 35 min given back, 2 unknown. In time for 5 of 6 you joined through hz.";

  it("stands under the cards of the menu and the sidebar, not in the small ones", async () => {
    const { unmount } = show("now-on-time-then", "sidebar", { week });
    expect(await screen.findByText(line)).toBeInTheDocument();
    unmount();
    show("now-on-time-then", "tile", { week });
    await screen.findByRole("region", { name: /^Now/ });
    expect(screen.queryByText(/This week/)).not.toBeInTheDocument();
  });

  it("says nothing it does not know, and nothing when hz has nothing to say", async () => {
    const quiet = { meetings: 3, in_time: 3, unknown: 0, given: 0, joined: 0, on_time: 0 };
    const { unmount } = show("now-on-time-then", "window", { week: quiet });
    expect(await screen.findByText("This week: 3 of 3 meetings ended in time.")).toBeInTheDocument();
    unmount();
    show("now-on-time-then", "window", { week: null });
    await screen.findByRole("region", { name: /^Now/ });
    expect(screen.queryByText(/This week/)).not.toBeInTheDocument();
  });

  it("says beside it where its counts come from", async () => {
    const about = { missing: "How a meeting ended when you pressed nothing; it counts as unknown." };
    show("now-on-time-then", "sidebar", { week: { ...week, about } });
    const line = await screen.findByText(/^This week/);
    await userEvent.setup().click(screen.getByRole("button", { name: "About these numbers" }));
    expect(screen.getByRole("dialog", { name: "About these numbers" })).toHaveTextContent(about.missing);
    expect(line.parentElement).toContainElement(screen.getByRole("button", { name: "About these numbers" }));
  });
});

it.each(VARIANTS)(
  "says maybe on the running meeting I said maybe to (%s), and nothing on an accepted one",
  async (variant) => {
    const answer = structuredClone(FIXTURES["now-on-time-then"]);
    const first = answer?.first as { event: { response?: string | null } };
    first.event.response = "tentative";
    const { container, unmount } = show("now-on-time-then", variant, answer as unknown as Record<string, unknown>);
    const card = await screen.findByRole("region", { name: /^Now/ });
    expect(within(card).getAllByText("Maybe")).toHaveLength(1);
    expect(card.querySelector("[data-look]")).toHaveAttribute("data-look", "maybe");
    await expectAccessible(container);
    unmount();
    first.event.response = "accepted";
    show("now-on-time-then", variant, answer as unknown as Record<string, unknown>);
    await screen.findByRole("region", { name: /^Now/ });
    expect(document.querySelector("[data-answer]")).toBeNull();
  },
);
