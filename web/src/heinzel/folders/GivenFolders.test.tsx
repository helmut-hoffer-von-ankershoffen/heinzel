import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { GivenFolders } from "./GivenFolders";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const garden = { path: "/Users/mira/Documents/Garden", name: "Garden", change: false, why: "", history: false };
const letters = {
  path: "/Users/mira/Letters",
  name: "Letters",
  change: true,
  why: "It is no longer there.",
  history: false,
};

function shown(folders: (typeof garden)[] | null) {
  let now = folders ?? [];
  const list = () => ({ machine: "Mac mini", folders: now });
  const api = mockApi({
    ...(folders ? { "/api/heinzel/given-folders": list } : {}),
    "/api/heinzel/give-folder": async (request: Request) => {
      const { path, change } = await request.clone().json();
      now = now.map((folder) => (folder.path === path ? { ...folder, change } : folder));
      return list();
    },
    "/api/heinzel/take-folder": async (request: Request) => {
      const { path } = await request.clone().json();
      now = now.filter((folder) => folder.path !== path);
      return list();
    },
  });
  const sent = async (end: string) => {
    const call = api.calls.findLast(({ url }) => url.endsWith(end));
    return call?.clone().json();
  };
  return {
    sent,
    ...render(<Providers client={queryClient()}>{<GivenFolders sessionId={session} name="Pip" />}</Providers>),
  };
}

it("shows each folder with what Pip may do in it, and changes that with one press", async () => {
  const { container, sent } = shown([garden, letters]);
  expect(await screen.findByRole("heading", { name: "Folders you gave Pip" })).toBeInTheDocument();
  expect(screen.getByText("~/Documents/Garden")).toBeInTheDocument();
  expect(screen.getByText("They are on Mac mini.")).toBeInTheDocument();
  const may = screen.getByRole("radiogroup", { name: "Garden" });
  expect(within(may).getByRole("radio", { name: "Look" })).toBeChecked();
  await expectAccessible(container);
  await userEvent.click(within(may).getByRole("radio", { name: "Look and change" }));
  await waitFor(() => expect(within(may).getByRole("radio", { name: "Look and change" })).toBeChecked());
  expect(await sent("/give-folder")).toEqual({ session_id: session, path: garden.path, change: true });
  // One that can't be used says why, and has only the way back.
  expect(screen.getByText("It is no longer there.")).toBeInTheDocument();
  expect(screen.queryByRole("radiogroup", { name: "Letters" })).not.toBeInTheDocument();
});

it("says of a folder under git, also one given long ago, that all ever committed can be read", async () => {
  shown([garden, { ...garden, path: "/Users/mira/shop", name: "Shop", history: true }]);
  expect(await screen.findAllByText(/Pip can make a copy of it and read all that was ever committed/)).toHaveLength(1);
});

it("takes one back, says so, and keeps the keyboard near", async () => {
  const { sent } = shown([garden]);
  await userEvent.click(await screen.findByRole("button", { name: "Take back Garden" }));
  expect(await screen.findByText("Taken back. Pip can't open it any more.")).toBeInTheDocument();
  expect(await sent("/take-folder")).toEqual({ session_id: session, path: garden.path });
  expect(screen.queryByText("Garden")).not.toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("heading", { name: "Folders you gave Pip" })).toHaveFocus());
});

it.each([
  ["there are none", []],
  ["hz has no such list", null],
])("draws nothing when %s", async (_when, folders) => {
  const { container } = shown(folders);
  await new Promise((done) => setTimeout(done, 50));
  expect(container).toBeEmptyDOMElement();
});
