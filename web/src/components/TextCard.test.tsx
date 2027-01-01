import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import type { AskHeinzel } from "@/chat/askHeinzel";
import { TodayWidgets, widgetText } from "@/components/Contributions";
import { expectAccessible, mockApi } from "@/test/render";
import type { WholeText } from "./TextCard";

const helga = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBB";
const long = "And so on. ".repeat(300).trim();
const brief = (more: Partial<WholeText> = {}): WholeText => ({
  kind: "text",
  title: "Morning brief",
  text: `## Today\n\n**Two meetings**, and [the plan](https://example.org/plan).\n\n- A letter\n\n${long}`,
  made_at: { kind: "time", at: new Date().toISOString() },
  heinzel: { session_id: helga, name: "Helga", look: { age: "grown", build: "regular", hat: "green" } },
  actions: [],
  ...more,
});

function Address() {
  const { pathname, search } = useLocation();
  return <output>{`${pathname}${search}`}</output>;
}

/** As the server sends it: a card with the start, for an app that doesn't know the kind. */
const sent = (whole: WholeText) => ({
  kind: "card",
  title: whole.title,
  body: "Today",
  tone: "neutral",
  actions: whole.actions,
  whole,
});

function show(whole: WholeText, others: WholeText[] = [], ask?: AskHeinzel, id = "acme:brief") {
  const views = [whole, ...others].map((one, index) => ({
    id: `job-${index}`,
    label: `${one.heinzel?.name}: ${one.title}`,
    widget: sent(one),
  }));
  mockApi({
    "/api/system/ui/widgets": [
      {
        id,
        module: "acme",
        slots: { today: true },
        refresh: 60,
        widget: sent(whole),
        views: others.length > 0 ? views : null,
      },
    ],
  });
  return render(
    <QueryClientProvider client={queryClient()}>
      <MemoryRouter>
        <ul>
          <TodayWidgets ask={ask} />
        </ul>
        <Address />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** The browser's measure of a text, which jsdom hasn't. */
const high = (rem: number) => vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(rem * 16);

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("shows the whole text with who wrote it and when, and nothing to unfold", async () => {
  high(42); // a brief of 150 words on a phone
  const { container } = show(brief());
  expect(await screen.findByText(long)).toBeVisible();
  const card = screen.getByRole("heading", { name: "Morning brief" }).closest("li") as HTMLElement;
  expect(within(card).getByText(/^Helga, today at \d\d:\d\d$/)).toBeVisible();
  expect(within(card).getAllByRole("heading")).toHaveLength(1);
  expect(within(card).getByRole("link", { name: "the plan" })).toHaveAttribute("href", "https://example.org/plan");
  expect(card.querySelector("[class*='line-clamp'], [class*='overflow-y'], details")).toBeNull();
  expect(within(card).queryByRole("button", { name: "Read all of it" })).toBeNull();
  expect(card).toHaveAttribute("data-size", "medium");
  await expectAccessible(container);
});

it("shows the start of a long report, and all of it on a press or once the keyboard goes into it", async () => {
  high(60);
  const { container } = show(brief());
  const more = await screen.findByRole("button", { name: "Read all of it" });
  const text = () => container.querySelector("[data-folded]");
  expect(more).toHaveAttribute("aria-expanded", "false");
  expect(text()).toHaveClass("max-h-128");
  await expectAccessible(container);
  await userEvent.click(more);
  expect(text()).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Show less" }));
  expect(text()).not.toBeNull();
  screen.getByRole("link", { name: "the plan" }).focus();
  await waitFor(() => expect(text()).toBeNull());
});

it("shows hz's own lines first, as plain text, and never folds them", async () => {
  high(60);
  const notes = ["hz could not read everything: [Family](https://login.example/hz): your sign-in ended."];
  show(brief({ notes, text: `<!-- ${long}` }));
  const line = await screen.findByText(notes[0] as string);
  expect(line).toBeVisible();
  expect(line.closest("ul")).toHaveClass("border-warn");
  expect(line.closest("[data-folded]")).toBeNull();
  expect(within(line).queryByRole("link")).toBeNull();
});

it("shows hz's line alone while there is no report", async () => {
  const { container } = show(brief({ notes: ["Helga is writing the first report."], text: "", made_at: null }));
  const line = await screen.findByText("Helga is writing the first report.");
  expect(line).toBeVisible();
  expect(line.closest("ul")).not.toHaveClass("border-warn");
  expect(container.querySelector("[data-folded], [aria-expanded]")).toBeNull();
});

it("never folds what a button answers for", async () => {
  high(60);
  show(brief({ actions: [{ label: "Publish", icon: null, effect: { kind: "navigate", path: "/plugins" } }] }));
  await screen.findByRole("button", { name: "Publish" });
  expect(screen.queryByRole("button", { name: "Read all of it" })).toBeNull();
});

it("holds several reports in one card, and the picture opens the chat of the one that shows", async () => {
  const kuno = "hz-01ARZ3NDEKTSV4RRFFQ69G5FBC";
  show(brief(), [
    brief({ title: "What we eat", text: "Soup.", heinzel: { session_id: kuno, name: "Kuno", look: {} } } as never),
  ]);
  expect(await screen.findByRole("group", { name: "Reports of your Heinzels" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Hide Reports of your Heinzels" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("tab", { name: "Kuno: What we eat" }));
  const [corner] = await screen.findAllByRole("button", { name: "Open the chat with Kuno" });
  await userEvent.click(corner as HTMLElement);
  expect(screen.getByText(`/heinzel?chat=${kuno}`)).toBeInTheDocument();
});

it("opens the chat of the Heinzel that wrote it, from its picture and from the corner", async () => {
  show(brief());
  const [corner, head, ...others] = await screen.findAllByRole("button", { name: "Open the chat with Helga" });
  expect(others).toEqual([]);
  for (const button of [head, corner]) {
    await userEvent.click(button as HTMLElement);
    expect(screen.getByRole("status")).toHaveTextContent(`/heinzel?chat=${helga}`);
  }
});

it("draws no picture, no HTML and no button to run something", async () => {
  const text =
    'One.\n\n![a cat](https://example.org/cat.png) ![shot](/changelog-media/0.9.1/a.png)\n\n<img src="x" onerror="alert(1)">\n\n```sh\nhz doctor\n```\n\nTwo.';
  show(brief({ text, heinzel: null, made_at: null }));
  expect(await screen.findByText("Two.")).toBeVisible();
  const card = screen.getByRole("heading", { name: "Morning brief" }).closest("li") as HTMLElement;
  expect(card.querySelector("img, pre")).toBeNull();
  expect(card).not.toHaveTextContent(/cat|onerror/);
  expect(within(card).getByText("hz doctor")).toBeVisible();
  expect(within(card).getAllByRole("button")).toHaveLength(1); // Hide
});

it("offers to ask about a text, but not about a report that stands in its Heinzel's own chat", async () => {
  const ask = { name: "Pip", ask: vi.fn() };
  const first = show(brief({ heinzel: null }), [], ask);
  await userEvent.click(await screen.findByRole("button", { name: "Ask Pip" }));
  expect(ask.ask).toHaveBeenCalledWith(
    expect.stringMatching(/^On my Today page the card “Morning brief” says: ## Today/),
  );
  first.unmount();
  show(brief(), [], ask);
  await screen.findAllByRole("button", { name: "Open the chat with Helga" });
  expect(screen.queryByRole("button", { name: "Ask Pip" })).toBeNull();
});

it("keeps up to three buttons under the text", async () => {
  const actions = ["Publish", "Change it", "Not now"].map((label) => ({
    label,
    icon: null,
    effect: { kind: "navigate" as const, path: "/plugins" },
  }));
  show(brief({ actions }));
  for (const { label } of actions) expect(await screen.findByRole("button", { name: label })).toBeVisible();
});

it("hands the whole text on, not the start an older app shows", () => {
  const whole = brief();
  const card = { kind: "card" as const, title: whole.title, body: "Today", tone: "neutral" as const, whole };
  expect(widgetText(card)).toBe(`Morning brief: ${whole.text}`);
  expect(widgetText({ ...card, whole: null })).toBe("Morning brief: Today");
});

it("compares explicit readings only on job reports with no outstanding notes", async () => {
  const text = "CPU 45 °C · Limit 70 °C\nAll clear.";
  const view = show(brief({ text }), [], undefined, "heinzel:job-reports");
  expect(await screen.findByText("All clear.")).toBeVisible();
  expect(screen.getAllByRole("definition").map((row) => row.textContent)).toEqual(["45 °C", "70 °C"]);
  view.unmount();
  const older = show(brief({ text, notes: ["This is the report before it."] }), [], undefined, "heinzel:job-reports");
  expect(await screen.findByText("This is the report before it.")).toBeVisible();
  expect(screen.queryByRole("definition")).toBeNull();
  older.unmount();
  show(brief({ text }));
  await screen.findByRole("heading", { name: "Morning brief" });
  expect(screen.queryByRole("definition")).toBeNull();
});
