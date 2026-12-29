import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it } from "vitest";
import { NoNotes, Tags } from "./Notes";
import type { NoteList } from "./queries";

function Chosen({ list }: { list: NoteList }) {
  const [tag, setTag] = useState("");
  return <Tags list={list} tag={tag} onTag={setTag} />;
}

it("filters by one tag at a time, and by none again", async () => {
  const tags = [
    { tag: "garden", notes: 3 },
    { tag: "home", notes: 1 },
  ];
  render(<Chosen list={{ tags } as NoteList} />);
  const user = userEvent.setup();
  const any = screen.getByRole("radio", { name: "Any tag" });
  expect(any).toBeChecked();
  await user.click(screen.getByRole("radio", { name: "#garden 3" }));
  expect(any).not.toBeChecked();
  await user.click(screen.getByRole("radio", { name: "#home 1" }));
  expect(screen.getAllByRole("radio", { checked: true })).toEqual([screen.getByRole("radio", { name: "#home 1" })]);
  await user.click(any);
  expect(any).toBeChecked();
});

it("names the files that count as no notes, and says why", () => {
  const { container, rerender } = render(<NoNotes list={{ unread: [], called_as_lists: [] } as unknown as NoteList} />);
  expect(container).toBeEmptyDOMElement();
  const list = { unread: [], called_as_lists: ["larch/log.md", "larch/Trips/index.md"] };
  rerender(<NoNotes list={list as unknown as NoteList} />);
  expect(screen.getByText(/Give them another name.*: larch\/log\.md, larch\/Trips\/index\.md$/)).toBeVisible();
});
