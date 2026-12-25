import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Star } from "lucide-react";
import { expect, it, vi } from "vitest";
import { expectAccessible } from "@/test/render";
import { PaneLeave } from "./PaneActions";
import { type StatusLine, StatusLines } from "./StatusLines";

const line = (text: string, more: Partial<StatusLine> = {}): StatusLine => ({ text, tone: "neutral", ...more });
const front = (text: string) => screen.getByText(text).closest("li")?.querySelector("[data-line-sign]");

it("puts nothing before neutral lines, not even an empty place", async () => {
  const { container } = render(<StatusLines lines={[line("Jobs: 4"), line("Last check 2 min ago")]} />);
  expect(container.querySelector("[data-line-sign], [data-line-dot], svg")).toBeNull();
  await expectAccessible(container);
});

it("starts all words in one column: an icon in its tone, a dot for a warning without one, else an empty place", () => {
  const lines = [line("Plays", { icon: Star, tone: "ok" }), line("Failing", { tone: "warn" }), line("Jobs: 4")];
  render(<StatusLines lines={lines} />);
  expect(front("Plays")?.querySelector("svg")).toHaveClass("text-ok");
  expect(front("Plays")?.querySelector("[data-line-dot]")).toBeNull();
  expect(front("Failing")?.querySelector("[data-line-dot]")).toHaveClass("bg-warn");
  expect(front("Jobs: 4")).toBeEmptyDOMElement();
  // The place is the same size in every line, so the words begin below one another.
  for (const { text } of lines) expect(front(text)).toHaveClass("size-4", "shrink-0");
});

it("gives a picture in its own colours a dot where something needs attention", () => {
  const Picture = Object.assign((props: { className?: string }) => <img alt="" {...props} />, { ownColours: true });
  render(<StatusLines lines={[line("Offline", { icon: Picture, tone: "bad" }), line("Here", { icon: Picture })]} />);
  expect(front("Offline")?.querySelector("[data-line-dot]")).toHaveClass("bg-bad");
  expect(front("Here")?.querySelector("[data-line-dot]")).toBeNull();
});

it("makes a line with something to press one button, by mouse and by keyboard, and closes the pane it leaves", async () => {
  const [go, run, leave] = [vi.fn(), vi.fn(), vi.fn()];
  render(
    <PaneLeave.Provider value={leave}>
      <StatusLines
        lines={[line("Open the player", { press: go, leaves: true }), line("Next song", { press: run }), line("Quiet")]}
      />
    </PaneLeave.Provider>,
  );
  expect(screen.getAllByRole("button")).toHaveLength(2);
  await userEvent.click(screen.getByRole("button", { name: "Next song" }));
  expect([run.mock.calls.length, leave.mock.calls.length]).toEqual([1, 0]);
  screen.getByRole("button", { name: "Open the player" }).focus();
  await userEvent.keyboard("{Enter}");
  expect([go.mock.calls.length, leave.mock.calls.length]).toEqual([1, 1]);
  expect(within(screen.getByText("Quiet").closest("li") as HTMLElement).queryByRole("button")).toBeNull();
});
