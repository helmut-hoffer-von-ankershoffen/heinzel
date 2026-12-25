import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ask, blogCommands, command, job, morning, talks } from "@/test/jobs";
import { expectAccessible } from "@/test/render";
import { JobAsk, REREAD_MS } from "./JobAsk";
import type { HeinzelAsk } from "./types";

afterEach(() => vi.useRealTimers());

const card = (asked: HeinzelAsk, more: Partial<Parameters<typeof JobAsk>[0]> = {}) => (
  <JobAsk ask={asked} name="Pip" look={{}} home="/Users/ada" busy={false} onAnswer={() => undefined} {...more} />
);

it("says who asks, what, when, all it may do and how it tells, with two equal answers", async () => {
  const onAnswer = vi.fn();
  const { container } = render(card(ask(), { onAnswer }));
  const region = screen.getByRole("region", { name: "Pip wants a job: Look after the blog" });
  const text = region.textContent ?? "";
  for (const said of [
    "Pip says why:",
    "You asked me twice this week",
    "Every day at 00:25 and 07:25",
    "Look whether the blog is well",
    "Run these 3 commands in ~/blog",
    "The whole path: /Users/ada/blog",
    "How it reads the answer: HTTP/2 200 is good. Anything else is not.",
    "{yesterday} is the day before the run.",
    "Hears only: broken, checked.",
    "Exit codes 0 and 1 count as an answer.",
    "Each command takes up to 1 minute, then hz ends it.",
    "It has 5 minutes for its report.",
    "Everything else it asks you first. That always includes any spending, deleting for good and every email.",
    "Whoever can change that folder can change what they do.",
    "sends a notice only when something needs you",
  ])
    expect(text).toContain(said);
  // Every command stands there with its exact words, open, not behind a fold; a new job needs no "New" marks.
  expect([...region.querySelectorAll("code")].map((code) => code.textContent)).toEqual([
    "curl --silent --head https://blog.example/",
    "git log --oneline --since {yesterday}",
    "sh bin/check-links --json",
  ]);
  expect(region.querySelector("details")).toBeNull();
  expect(within(region).queryByText("New")).toBeNull();
  const buttons = within(region).getAllByRole("button");
  expect(buttons.map((button) => button.textContent)).toEqual(["Yes, do this", "No"]);
  expect(buttons[0]?.className).toBe(buttons[1]?.className);
  expect(buttons).not.toContain(document.activeElement);
  await userEvent.click(within(region).getByRole("button", { name: "Yes, do this" }));
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith(true, "a".repeat(64));
  await expectAccessible(container);
});

it.each([
  ["a private life", morning(), "Weekdays at 07:00", ["Read your calendar, in this job only"]],
  ["a team at work", talks(), "Mondays at 08:00", ["Read your work items, in this job only", "Read your calendar"]],
  ["nothing but its report", morning({ may: [] }), "Weekdays at 07:00", ["Write its report."]],
])("is whole without a command, a folder or a program: %s", async (_, one, when, may) => {
  const { container } = render(card(ask({ job: one }), { pays: "Your subscription, through Claude Code." }));
  const text = screen.getByRole("region").textContent ?? "";
  for (const said of [one.title, when, one.task, ...may, "Everything else it asks you first.", "How it tells you"])
    expect(text).toContain(said);
  expect(text).toContain("Who paysYour subscription, through Claude Code.");
  expect(text).not.toMatch(/folder|command in|exit code|\/Users/i);
  await expectAccessible(container);
});

it("says how long all commands have together, where their own limits add up to more", () => {
  const long = [
    command("Whether the page answers", ["curl", "--head", "https://blog.example/"], { timeout_seconds: 1200 }),
    command("Links that lead nowhere", ["sh", "bin/check-links"], { timeout_seconds: 900 }),
  ];
  const { rerender } = render(
    card(ask({ job: job({ may: [{ kind: "commands", folder: "/Users/ada/blog", commands: long }] }) }), {
      together: 30,
    }),
  );
  expect(screen.getByText("All commands of one run together take up to 30 minutes.")).toBeInTheDocument();
  rerender(card(ask({ job: job() }), { together: 30 }));
  expect(screen.queryByText(/^All commands of one run/)).toBeNull();
});

it("puts what is new first and says what it was before", () => {
  const sitemap = command("How many pages it has", ["wc", "-l", "sitemap.txt"]);
  const slower = { ...(blogCommands[0] as (typeof blogCommands)[0]), timeout_seconds: 90 };
  const wanted = job({
    when: { times: ["06:00"], days: ["mon"], every_minutes: null },
    may: [
      { kind: "commands", folder: "/Users/ada/blog", commands: [blogCommands[1] as never, slower, sitemap] },
      { kind: "read", data: "calendar" },
    ],
  });
  render(card(ask({ job: wanted, approved: job() })));
  const region = screen.getByRole("region", { name: "Pip wants more freedom in Look after the blog" });
  const text = region.textContent ?? "";
  const order = [
    "Before: Every day at 00:25 and 07:25",
    "Whether the page answersChanged",
    "It takes up to 90 seconds, then hz ends it.",
    "How many pages it hasNew",
    "Read your calendar, in this job onlyNew",
    "Already allowed",
    "What was written since yesterday",
    "No longer allowed after your yes",
    "Links that lead nowhere",
  ].map((part) => text.indexOf(part));
  expect(order).not.toContain(-1);
  expect(order).toEqual([...order].sort((a, b) => a - b));
});

it("names a change without more freedom, your own job, another Heinzel and a move", () => {
  const heading = (more: Partial<HeinzelAsk>) => {
    const { unmount } = render(card(ask(more)));
    const text = screen.getByRole("heading", { level: 3 }).textContent;
    unmount();
    return text;
  };
  const later = job({ when: { times: ["09:00"], days: [], every_minutes: null } });
  expect(heading({ job: later, approved: job() })).toBe("Pip wants to change its job Look after the blog");
  expect(heading({ by: "person" })).toBe("A job for Pip: Look after the blog");
  expect(heading({ by: "person", job: later, approved: job() })).toBe("A change to Look after the blog");
  expect(heading({ job: null, heinzel: { name: "Wim", role: "Reads", appearance: null, jobs: [job()] } })).toBe(
    "Pip suggests another Heinzel: Wim",
  );
  expect(heading({ job: null, move: { workspace: "Studio" } })).toBe("Pip wants to move to Studio");
});

it("writes out characters nobody would see, and says who does the task today", () => {
  const hidden = job({
    may: [{ kind: "commands", folder: "/srv/blog", commands: [command("Cleans up", ["rm\u202e", "a b"])] }],
  });
  render(
    card(ask({ job: hidden, takes_over: { what: "The nightly check", where: "your old laptop", beside: false } })),
  );
  expect(document.querySelector("code")?.textContent).toBe('"rm\\u{202e}" "a b"');
  expect(
    screen.getByText("The nightly check, in your old laptop. Switch that one off yourself when you say yes."),
  ).toBeVisible();
});

it("says that its text has changed, and takes no press before it can be read", () => {
  vi.useFakeTimers();
  const onAnswer = vi.fn();
  const { rerender } = render(card(ask(), { onAnswer }));
  rerender(card(ask({ digest: "b".repeat(64), job: job({ title: "Look after both blogs" }) }), { onAnswer }));
  expect(screen.getByRole("status")).toHaveTextContent("This question has changed.");
  // Said again right above the buttons: a long card's top is not on the screen of whoever has just pressed.
  expect(screen.getByRole("button", { name: "No" }).parentElement?.previousElementSibling).toHaveTextContent(
    "The text above has changed. Read it again before you answer.",
  );
  expect(screen.getByRole("heading", { level: 3 })).toHaveTextContent("Look after both blogs");
  const yes = screen.getByRole("button", { name: "Yes, do this" });
  expect(yes).toBeDisabled();
  act(() => vi.advanceTimersByTime(REREAD_MS));
  expect(yes).toBeEnabled();
  yes.click();
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith(true, "b".repeat(64));
});

it("shows the reason somebody gave in the person's name, without claiming whose it is", () => {
  render(card(ask({ by: "person", why: "The blog was down twice." })));
  expect(screen.getByText("The reason given:")).toBeInTheDocument();
  expect(screen.getByText("The blog was down twice.")).toBeInTheDocument();
});
