import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it } from "vitest";
import { Prose } from "@/components/Prose";
import type { Note } from "./queries";
import { Sources, Standing } from "./Standing";

const AT = "2026-05-04T10:00:00Z";
const check = (by: string, current = true) => ({ by, person: by.startsWith("human:"), at: AT, current });
const SAYS_NOTHING = {
  status: "stable",
  fresh: "",
  stale_after: "",
  instead: null,
  tier: "unverified",
  checks: [],
  sources: [],
};
const shown = (standing: object, { by = "Nele", strangers = false } = {}) => {
  const row = { by: { name: by }, mark: { strangers, private: [] } };
  const note = { row, standing: { ...SAYS_NOTHING, ...standing } } as unknown as Note;
  return render(
    <MemoryRouter>
      <Standing note={note} />
      <Sources note={note} />
    </MemoryRouter>,
  ).container;
};

it("says nothing where the note says nothing", () => {
  expect(shown({})).toBeEmptyDOMElement();
});

it("doesn't tell the person that they confirmed what they wrote themselves", () => {
  expect(shown({ tier: "human-reviewed", checks: [check("human:owner")] }, { by: "" })).toBeEmptyDOMElement();
});

it("tells a person's word, a program's word and an old one apart", () => {
  shown({ tier: "human-reviewed", checks: [check("acme/1"), check("human:owner")] });
  expect(screen.getByText(/^Confirmed: You, /)).toBeVisible();
  shown({ tier: "machine-confirmed", checks: [check("acme/1")] });
  expect(screen.getByText(/^Checked by a program: acme\/1/)).toBeVisible();
  shown({ checks: [check("human:ida", false)] });
  expect(screen.getByText("It was confirmed before its last change.")).toBeVisible();
});

it("names the note that took the place of one, and a day that can't be read", () => {
  shown({ status: "deprecated", instead: { note: "n-1", title: "New hall" }, fresh: "unclear", stale_after: "soon" });
  expect(screen.getByRole("button", { name: "Now there is New hall" })).toBeVisible();
  expect(screen.getByText(/can't be read \(“soon”\)/)).toBeVisible();
});

it("links to a source, but not out of what a stranger may have written", () => {
  const sources = [{ resource: "https://example.org/a", id: "", title: "Plan", author: "", last_modified: "" }];
  shown({ sources });
  expect(screen.getByRole("link", { name: "Plan" })).toHaveAttribute("href", "https://example.org/a");
  const { innerHTML } = shown({ sources }, { strangers: true });
  expect(innerHTML).toContain("Plan");
  expect(innerHTML).not.toContain("href");
});

it("shows a footnote below the text, without an arrow that leads nowhere", () => {
  const { container } = render(<Prose>{"One[^a].\n\n[^a]: Said so."}</Prose>);
  expect(container).toHaveTextContent("One1.");
  expect(container).toHaveTextContent("Said so.");
  expect(container).not.toHaveTextContent("↩");
});
