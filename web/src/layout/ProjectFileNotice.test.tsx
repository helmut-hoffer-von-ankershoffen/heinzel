import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it } from "vitest";
import type { SchemaConfigReport } from "@/api/client";
import { expectAccessible } from "@/test/render";
import { ProjectFileNotice } from "./ProjectFileNotice";

afterEach(() => localStorage.clear());

const report = (ignored: string[]): SchemaConfigReport => ({
  files: [{ scope: "project", path: "/work/hz.toml", exists: true }],
  settings: [],
  can_reveal: false,
  file_manager: "Finder",
  ignored_in_project: ignored,
});

it("names what a project's file sets though it doesn't count, once", async () => {
  const { container, unmount } = render(<ProjectFileNotice report={report(["hz.state_dir", "clock.zones"])} />);
  expect(screen.getByText(/\/work\/hz\.toml sets hz\.state_dir and clock\.zones/)).toBeInTheDocument();
  await expectAccessible(container);
  await userEvent.setup().click(screen.getByRole("button", { name: "Close this note" }));
  expect(container).toBeEmptyDOMElement();
  unmount();
  const again = render(<ProjectFileNotice report={report(["hz.state_dir", "clock.zones"])} />);
  expect(again.container).toBeEmptyDOMElement();
  again.unmount();
  render(<ProjectFileNotice report={report(["hz.features"])} />);
  expect(screen.getByText(/sets hz\.features/)).toBeInTheDocument(); // another one is news
});

it("says nothing when everything in the file counts", () => {
  const { container } = render(<ProjectFileNotice report={report([])} />);
  expect(container).toBeEmptyDOMElement();
});
