import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import type { AlbumSnapshot } from "./album";
import { resetDock, setPhoneDocked } from "./dock";
import { SoundButton } from "./SoundControls";
import { resetSound } from "./store";

const SNAPSHOT: AlbumSnapshot = {
  phase: "ready",
  verified: 1,
  total: 1,
  verifiedBytes: 1,
  receivedBytes: 1,
  totalBytes: 1,
  error: null,
  title: "Berlin Morning",
  playing: false,
  repeatMode: "Off",
};

afterEach(() => {
  resetSound();
  resetDock();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function phone() {
  vi.stubGlobal("navigator", { userAgent: "iPhone", platform: "iPhone", maxTouchPoints: 1 });
  vi.stubGlobal("heinzelDesktop", {
    album: vi.fn(async () => SNAPSHOT),
    albumRelease: true,
    mobileWorkspace: true,
  });
  mockApi({
    ...shell,
    "/api/system/sound/list": {
      selected: null,
      effective: null,
      volume: 50,
      follow_theme: false,
      mute_in_meetings: false,
      duck_while_typing: false,
      signals: {},
      soundscapes: [
        {
          name: "rain",
          title: "Rain",
          kind: "layers",
          plugin: "heinzel",
          module: "system.sound",
          selected: false,
          effective: false,
          fade_seconds: 1,
          layers: [],
        },
      ],
    },
  });
}

async function pickInDrawer(name = /Dreaming of Electric Snow/) {
  phone();
  const closeNavigation = vi.fn();
  const user = userEvent.setup();
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <SoundButton closeNavigation={closeNavigation} />
      </MemoryRouter>
    </Providers>,
  );
  await user.click(await screen.findByRole("button", { name: /^Choose a soundscape/ }));
  const picker = await screen.findByRole("dialog", { name: "Sound" });
  await user.click(within(picker).getByRole("radio", { name }));
  expect(picker).not.toBeInTheDocument();
  return closeNavigation;
}

describe("a Sound pick in the phone drawer", () => {
  it("keeps the drawer open: the player it asked for is docked there", async () => {
    expect(await pickInDrawer()).not.toHaveBeenCalled();
  });

  it("closes the drawer for a player the viewer detached, which floats over the page", async () => {
    act(() => setPhoneDocked(false));
    expect(await pickInDrawer()).toHaveBeenCalledOnce();
  });

  it("closes the drawer for a layered soundscape, which has no player to show", async () => {
    expect(await pickInDrawer(/Rain/)).toHaveBeenCalledOnce();
  });

  it("uncovers the player in the drawer it was picked in", async () => {
    const width = window.innerWidth;
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 390 });
    try {
      phone();
      const user = userEvent.setup();
      renderAt("/doctor");
      await user.click(screen.getByRole("button", { name: "Open navigation" }));
      const drawer = await screen.findByRole("dialog", { name: "Main" });
      expect(drawer).not.toHaveAttribute("data-inline");
      await user.click(await within(drawer).findByRole("button", { name: /^Choose a soundscape/ }));
      await user.click(await screen.findByRole("radio", { name: /Dreaming of Electric Snow/ }));
      expect(await screen.findByRole("region", { name: "Dreaming of Electric Snow player" })).toBeVisible();
      // A modal drawer lies in the top layer, over the player: with the player it is open and not modal.
      expect(drawer).toHaveAttribute("open");
      expect(drawer).toHaveAttribute("data-inline", "true");
    } finally {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: width });
    }
  });
});
