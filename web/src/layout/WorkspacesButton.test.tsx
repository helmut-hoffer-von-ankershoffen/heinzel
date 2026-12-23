import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { WorkspacesButton } from "./WorkspacesButton";

afterEach(() => vi.unstubAllGlobals());

const app = (several: (() => Promise<boolean>) | undefined, mobileWorkspace = true) => {
  const open = vi.fn(async () => true);
  vi.stubGlobal("heinzelDesktop", {
    mobileWorkspace,
    workspaces: { currentName: async () => "Studio", open, several },
  });
  return open;
};

it("is one tap to the list for whoever has more than one workspace", async () => {
  const open = app(async () => true);
  render(<WorkspacesButton />);
  await userEvent.click(await screen.findByRole("button", { name: "Workspaces" }));
  expect(open).toHaveBeenCalledTimes(1);
});

it("stays away with one workspace, and comes once there is another", async () => {
  let more = false;
  app(async () => more);
  render(<WorkspacesButton />);
  await act(async () => undefined);
  expect(screen.queryByRole("button")).toBeNull();
  more = true;
  act(() => void window.dispatchEvent(new Event("focus")));
  expect(await screen.findByRole("button", { name: "Workspaces" })).toBeVisible();
});

it.each([
  ["an older app", undefined, true],
  ["the Mac app", async () => true, false],
])("shows nothing in %s", async (_, several, mobile) => {
  app(several, mobile);
  render(<WorkspacesButton />);
  await waitFor(() => expect(screen.queryByRole("button")).toBeNull());
});
