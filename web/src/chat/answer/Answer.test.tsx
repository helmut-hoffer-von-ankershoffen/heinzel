import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it } from "vitest";
import { expectAccessible } from "@/test/render";
import { Answer } from "./Answer";

const show = (text: string, state: "whole" | "writing" | "cut" = "whole", messageId = "m1") =>
  render(
    <MemoryRouter>
      <Answer sessionId="s1" messageId={messageId} text={text} state={state} />
    </MemoryRouter>,
  );

beforeEach(() => localStorage.clear());

it("shows a letter with who it goes to, and buttons only once it is whole", async () => {
  const letter = "```draft\nTo: anna@example.com\nSubject: The heating\n\nHello,\nit is cold.\n```";
  const { container, unmount } = show(letter);
  const draft = screen.getByRole("region", { name: "The heating" });
  expect(draft).toHaveTextContent("it is cold.");
  expect(within(draft).getByRole("button", { name: "Copy" })).toBeVisible();
  expect(within(draft).getByRole("button", { name: "Change" })).toBeVisible();
  expect(within(draft).getByRole("link", { name: "Open in my mail program" })).toHaveAttribute(
    "href",
    expect.stringMatching(/^mailto:anna@example\.com\?subject=/),
  );
  await expectAccessible(container);
  unmount();
  show(letter, "writing");
  expect(screen.queryByRole("button")).toBeNull();
});

it("marks what a letter leaves open and says so once, but no link and no number in brackets", () => {
  const { container, unmount } = show(
    "```draft\nTo: [landlord's email]\n\nHello [1],\n[see](https://a.example)\n[your name]\n```",
  );
  const marked = () => [...container.querySelectorAll("mark")].map((one) => one.textContent);
  expect(marked()).toEqual(["[landlord's email]", "[your name]"]);
  expect(screen.getByText("Fill in what is marked before you send it.")).toBeVisible();
  unmount();
  show("```draft\nHappy birthday [1]!\n```");
  expect(screen.queryByText("Fill in what is marked before you send it.")).toBeNull();
});

it("shows numbers as a chart or as bars, and as their text when they are none", () => {
  show(
    "```bars\ntitle: Water\nMay: 12 m3\nJune: 15 m3\n```\n\n```chart\nMon: 7 h\nTue: 6 h\n```\n\n```bars\nno numbers\n```",
  );
  const bars = screen.getByRole("list", { name: "Water" });
  expect(
    within(bars)
      .getAllByRole("listitem")
      .map((one) => one.textContent),
  ).toEqual(["May12 m3", "June15 m3"]);
  expect(screen.getByRole("region", { name: "Chart" })).toHaveTextContent(
    "Lowest 6 h, highest 7 h. Mon: 7 h, Tue: 6 h",
  );
  expect(screen.getByText("no numbers")).toBeVisible();
});

it("keeps what was ticked off, for this answer and no other", () => {
  const list = "- [ ] Milk\n- [x] Bread";
  const first = show(list);
  fireEvent.click(screen.getByRole("checkbox", { name: "Milk" }));
  expect(screen.getByRole("checkbox", { name: "Milk" })).toBeChecked();
  first.unmount();
  const again = show(list);
  expect(screen.getByRole("checkbox", { name: "Milk" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "Bread" })).toBeChecked();
  again.unmount();
  show(list, "whole", "m2");
  expect(screen.getByRole("checkbox", { name: "Milk" })).not.toBeChecked();
});

it("draws a list and a link that are still being written as they will be, and neither can be pressed", () => {
  const text = "- [ ] Milk from [the shop](https://shop.example/milk)";
  const writing = show(text, "writing", "");
  expect(screen.getByRole("checkbox")).toBeDisabled();
  expect(screen.queryByRole("link")).toBeNull();
  const words = writing.container.textContent;
  expect(words).toContain("shop.example");
  writing.unmount();
  expect(show(text).container.textContent).toBe(words);
  expect(screen.getByRole("link")).toHaveAttribute("href", "https://shop.example/milk");
});

it("runs nothing a widget holds: markup and links in it stay words", () => {
  const { container } = show("```draft\nSubject: <img src=x>\n\n<script>1</script> [a](javascript:1)\n```");
  expect(container.querySelector("img, script, a[href^='javascript']")).toBeNull();
  expect(container).toHaveTextContent("<script>1</script> [a](javascript:1)");
});
