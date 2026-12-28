// hz restarts itself, whatever the window shows: also a phone's chat, which has the whole window and no bottom bar.
import { screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

it("shows the countdown while the bottom bar is out of sight", async () => {
  mockApi({
    ...shell,
    "/api/auto-update": {
      enabled: true,
      reason: null,
      phase: "countdown",
      version: "1.0.0",
      core: "9.9.9",
      plugins: {},
      seconds_left: 30,
      apply_at: "2026-11-02T09:00:30Z",
      next_window_at: null,
      postponements: 0,
      message: null,
    },
  });
  renderAt("/doctor");
  const bar = (await screen.findByRole("contentinfo")).closest<HTMLElement>(".workspace-footer") as HTMLElement;
  bar.hidden = true;
  const place = bar.parentElement as HTMLElement;
  place.hidden = true;
  expect(await screen.findByRole("alertdialog")).toHaveTextContent("Heinzelmännchen updates itself in");
  expect(screen.queryByRole("contentinfo")).toBeNull();
});
