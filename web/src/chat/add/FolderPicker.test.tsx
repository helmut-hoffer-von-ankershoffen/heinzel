// Before the press that gives a folder, a person reads what more a Heinzel can read of one that is under git.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createRef } from "react";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import FolderPicker from "./FolderPicker";

it.each([true, false])("says before the press that all ever committed can be read: %s", async (history) => {
  const at = { machine: "Mac mini", parent: null, files: 3, closed: "" };
  const shop = { ...at, name: "shop", path: "/home/shop", folders: [], history };
  const home = { ...at, name: "home", path: "/home", folders: [{ name: "shop", path: "/home/shop" }], history: false };
  HTMLElement.prototype.scrollTo = vi.fn(); // jsdom has none
  mockApi({ "/api/heinzel/folders": ({ url }: Request) => (new URL(url).searchParams.has("path") ? shop : home) });
  render(
    <Providers client={queryClient()}>
      <FolderPicker sessionId="hz-1" name="Pip" opener={createRef()} onClose={() => {}} />
    </Providers>,
  );
  await userEvent.click(await screen.findByRole("button", { name: "shop" }));
  expect(await screen.findByText(/until you take it back/)).toBeInTheDocument();
  const said = screen.queryByText(/Pip can make a copy of it and read all that was ever committed/);
  expect(said !== null).toBe(history);
});
