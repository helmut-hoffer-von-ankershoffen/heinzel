import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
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

function show(whole: WholeText) {
  mockApi({
    "/api/system/ui/widgets": [
      {
        id: "acme:brief",
        module: "acme",
        slots: { today: true },
        refresh: 60,
        widget: { kind: "card", title: whole.title, body: "Today", tone: "neutral", actions: whole.actions, whole },
      },
    ],
  });
  return render(
    <QueryClientProvider client={queryClient()}>
      <MemoryRouter>
        <ul>
          <TodayWidgets />
        </ul>
        <Address />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

it("shows the whole text with who wrote it and when, and nothing to unfold", async () => {
  const { container } = show(brief());
  expect(await screen.findByText(long)).toBeVisible();
  const card = screen.getByRole("heading", { name: "Morning brief" }).closest("li") as HTMLElement;
  expect(within(card).getByText(/^Helga, today at \d\d:\d\d$/)).toBeVisible();
  expect(within(card).getAllByRole("heading")).toHaveLength(1);
  expect(within(card).getByRole("link", { name: "the plan" })).toHaveAttribute("href", "https://example.org/plan");
  expect(card.querySelector("[class*='line-clamp'], [class*='overflow-y'], details")).toBeNull();
  expect(card).toHaveAttribute("data-size", "medium");
  await expectAccessible(container);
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
