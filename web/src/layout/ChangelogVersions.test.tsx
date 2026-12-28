import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { expectAccessible } from "@/test/render";
import { ChangelogVersions } from "./ChangelogVersions";

const change = (kind: string, title: string, number: number | null, place: string | null = null) => ({
  kind,
  title,
  number,
  place,
  url: number === null ? null : `https://github.com/o/r/pull/${number}`,
});
const NOTHING = "Small repairs, nothing you need to know.";

describe("The changelog's versions", () => {
  it("shows the changes at once when nobody wrote a sentence, each kind under its name", async () => {
    // 0.9.99rc90 as it was: one bug fix without a sentence, and the window said "Small repairs".
    const { container } = render(
      <ChangelogVersions
        versions={[
          {
            version: "0.9.99rc90",
            day: "2026-12-28",
            sentences: [],
            changes: [
              change("Bug fixes", "Replies, cards and uploads that stuck or were lost", 1596, "chat"),
              change("Testing", "A walk waits", 1594),
              change("Bug fixes", "One without a pull request", null),
            ],
          },
          { version: "0.9.99rc89", day: "2026-12-27", sentences: [], changes: [] },
        ]}
      />,
    );
    const [own, before] = screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.closest("section"));
    const list = within(own as HTMLElement);
    expect(own).toHaveTextContent("28 Dec 2026");
    expect(list.getAllByRole("heading", { level: 4 }).map((kind) => kind.textContent)).toEqual([
      "Bug fixes",
      "Testing",
    ]);
    expect(list.getAllByRole("listitem").map((line) => line.textContent?.trim())).toEqual([
      "chat: Replies, cards and uploads that stuck or were lost #1596",
      "One without a pull request",
      "A walk waits #1594",
    ]);
    const link = list.getByRole("link", { name: "Pull request #1596" });
    expect(link).toHaveAttribute("href", "https://github.com/o/r/pull/1596");
    expect(link).toHaveAttribute("rel", "noreferrer noopener");
    expect(own).not.toHaveTextContent(NOTHING);
    expect(before).toHaveTextContent(NOTHING); // only a version without an entry of any kind
    await expectAccessible(container);
  });

  it("shows ten versions at once and goes on with the first of the ones before them", async () => {
    const versions = Array.from({ length: 23 }, (_, index) => ({
      version: `0.9.99rc${90 - index}`,
      day: null,
      sentences: [`Thing ${index}.`],
      changes: [],
    }));
    render(<ChangelogVersions versions={versions} />);
    const user = userEvent.setup();
    const shown = () => screen.getAllByRole("heading", { level: 3 });
    expect(shown()).toHaveLength(10);
    await user.click(screen.getByRole("button", { name: "Show earlier versions" }));
    expect(shown()).toHaveLength(20);
    expect(shown()[10]).toHaveFocus();
    await user.click(screen.getByRole("button", { name: "Show earlier versions" }));
    expect(shown()).toHaveLength(23);
    expect(shown()[20]).toHaveFocus();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
