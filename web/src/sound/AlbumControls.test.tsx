import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { createPortal } from "react-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { AlbumControls } from "./AlbumControls";
import type { AlbumAction, AlbumSnapshot } from "./album";
import { ALBUMS, FIRST_ALBUM } from "./albums";
import { DRAWER_EVENT, registerDrawerSlot, registerSlot, resetDock, setDocked } from "./dock";
import { resetSound, resume, soundState } from "./store";
import { ALBUM_SURFACE_CHANGE, useAlbumSurface } from "./useAlbumSurface";

const ALBUM_TITLE = FIRST_ALBUM.title;
const downloading: AlbumSnapshot = {
  phase: "downloading",
  verified: 2,
  total: 37,
  verifiedBytes: 100,
  receivedBytes: 200,
  totalBytes: 800,
  error: null,
  title: "Berlin Morning",
  playing: true,
  repeatMode: "Album",
  positionSeconds: 18,
  durationSeconds: 180,
  media: {
    albumID: "electric",
    selectedTrackID: "berlin-morning",
    tracks: [
      { id: "berlin-morning", title: "Berlin Morning" },
      { id: "berlin-evening", title: "Berlin Evening" },
    ],
    extendedVideo: null,
  },
};
afterEach(() => {
  resetSound();
  resetDock();
  vi.unstubAllGlobals();
});
async function open() {
  mockApi({
    ...shell,
    "/api/system/sound/list": {
      selected: "singularity",
      effective: "singularity",
      volume: 50,
      follow_theme: false,
      mute_in_meetings: false,
      duck_while_typing: false,
      signals: {},
      soundscapes: [
        {
          name: "singularity",
          title: "Singularity",
          kind: "stream",
          plugin: "heinzel",
          module: "system.sound",
          selected: true,
          effective: true,
          fade_seconds: 1,
          stream: {
            provider: "youtube",
            video: "abcdefghijk",
            embed_url: "https://www.youtube-nocookie.com/embed/abcdefghijk",
            frame_origin: "https://www.youtube-nocookie.com",
            watch_url: "https://www.youtube.com/watch?v=abcdefghijk",
          },
        },
      ],
    },
  });
  const user = userEvent.setup();
  const view = renderAt("/");
  await user.click(await screen.findByRole("button", { name: /^Choose a soundscape/ }));
  return { user, view, dialog: screen.getByRole("dialog", { name: "Sound" }) };
}
it("attaches an intentional iPhone album pick in the drawer and refreshes host mute", async () => {
  vi.stubGlobal("navigator", { userAgent: "iPhone", platform: "iPhone", maxTouchPoints: 1 });
  let status: AlbumSnapshot = { ...downloading, playing: false, active: false };
  const album = vi.fn(async (action: AlbumAction) => {
    if (action === "play") status = { ...status, playing: true, active: true };
    if (action === "releasePlayback") status = { ...status, active: false, playing: false };
    return status;
  });
  vi.stubGlobal("heinzelDesktop", { album, albumRelease: true });
  const { user, dialog } = await open();
  expect(album).not.toHaveBeenCalledWith("play");
  const slot = document.createElement("div");
  slot.hidden = true;
  slot.dataset.soundCompact = "true";
  act(() => registerSlot(slot));
  act(() => registerDrawerSlot(document.createElement("div"))); // the open drawer
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  const card = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  expect(card).toBeVisible();
  expect(card).toHaveAttribute("data-dock", "docked");
  await screen.findByRole("button", { name: /Choose a soundscape · Playing/ });
  status = { ...status, playing: false };
  act(() => window.dispatchEvent(new Event("pageshow")));
  await screen.findByRole("button", { name: /Choose a soundscape · Paused/ });
  expect(card).toBeVisible();
  status = { ...status, playing: true, muted: true, effectiveGain: 0 };
  act(() => window.dispatchEvent(new Event("heinzel-album-change")));
  await screen.findByRole("button", { name: /Choose a soundscape · Playing · Muted/ });
  await user.click(within(card).getByRole("button", { name: "Hide the player (sound keeps playing)" }));
  await waitFor(() => expect(card).not.toBeVisible());
  expect(album).not.toHaveBeenCalledWith("releasePlayback");
  expect(status.active).toBe(true);
  await user.click(screen.getByRole("button", { name: "Show the player" }));
  expect(card).toBeVisible();
});
it("starts attached to the phone drawer, pops out on request and docks again", async () => {
  vi.stubGlobal("heinzelDesktop", { album: vi.fn(async (_action: AlbumAction) => downloading) });
  const { user, dialog } = await open();
  const holder = document.createElement("div");
  holder.hidden = true;
  act(() => registerSlot(holder));
  const requests: boolean[] = [];
  const record = (event: Event) => requests.push((event as CustomEvent<boolean>).detail);
  window.addEventListener(DRAWER_EVENT, record);
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  // Attached from the first pick: with no drawer slot yet nothing shows, and the drawer is not forced open.
  expect(screen.queryByRole("region", { name: `${ALBUM_TITLE} player` })).toBeNull();
  expect(requests).toEqual([]);
  const slot = document.createElement("div");
  act(() => registerDrawerSlot(slot));
  const card = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  expect(card).toHaveAttribute("data-dock", "docked");
  expect(card).toBeVisible();
  await user.click(within(card).getByRole("button", { name: "Pop the player out of the sidebar" }));
  expect(requests).toEqual([false]);
  expect(card).toHaveAttribute("data-dock", "floating");
  expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "null")).toMatchObject({
    phone: false,
    phoneChosen: true,
  });
  await user.click(within(card).getByRole("button", { name: "Dock the player in the sidebar" }));
  expect(requests).toEqual([false, true]);
  expect(card).toHaveAttribute("data-dock", "docked");
  window.removeEventListener(DRAWER_EVENT, record);
});

it("restores a paused native session and closes on a system Stop without sending a command", async () => {
  let status: AlbumSnapshot = { ...downloading, playing: false, active: true };
  const album = vi.fn(async (_action: AlbumAction) => status);
  vi.stubGlobal("heinzelDesktop", { album, albumRelease: true });
  await open();
  const card = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  status = { ...status, active: false };
  act(() => window.dispatchEvent(new Event("heinzel-album-change")));
  await waitFor(() => expect(card).not.toBeInTheDocument());
  expect(album.mock.calls.every(([action]) => action === "status")).toBe(true);
});

describe("two albums", () => {
  const SET = ALBUMS[0] ?? FIRST_ALBUM;
  const lists: Record<string, { id: string; title: string }[]> = {
    [FIRST_ALBUM.id]: [
      { id: "berlin-morning", title: "Berlin Morning" },
      { id: "berlin-evening", title: "Berlin Evening" },
    ],
    [SET.id]: [
      { id: "kiritimati-were-not-alone", title: "We're Not Alone" },
      { id: "tokyo-bounce", title: "Bounce" },
    ],
  };
  /** A host with both albums, its last state saved before there were two or with either. */
  function host(albumID: string = FIRST_ALBUM.id, answer: () => Promise<void> = async () => undefined) {
    let status: AlbumSnapshot = {
      ...downloading,
      phase: "ready",
      playing: false,
      media: { albumID, selectedTrackID: null, tracks: lists[albumID] ?? [], extendedVideo: null },
    };
    const album = vi.fn(async (action: AlbumAction, options?: { albumID?: string }) => {
      if (action === "play") {
        await answer();
        const id = options?.albumID ?? FIRST_ALBUM.id;
        const tracks = lists[id] ?? [];
        status = {
          ...status,
          playing: true,
          title: tracks[0]?.title ?? "",
          media: { albumID: id, selectedTrackID: tracks[0]?.id ?? null, tracks, extendedVideo: null },
        };
      }
      return status;
    });
    vi.stubGlobal("heinzelDesktop", { album, albums: ALBUMS.map(({ id }) => id), clientFlavor: "native" });
    return album;
  }
  const radio = (dialog: HTMLElement, title: string) =>
    within(dialog).getByRole("radio", { name: new RegExp(title.replace(/[.?]/g, "\\$&")) });
  const reopen = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await screen.findByRole("button", { name: /^Choose a soundscape/ }));
    return screen.getByRole("dialog", { name: "Sound" });
  };

  it("lists both, newest first, each with its cover, title and second line, and marks the one that plays", async () => {
    const album = host();
    const { user, dialog } = await open();
    const rows = within(dialog)
      .getAllByRole("radio")
      .filter((row) => row.querySelector("img"));
    expect(rows.map((row) => row.textContent)).toEqual([
      "Stay Close Until We See the LightA DJ set: 14 midnights",
      "Dreaming of Electric SnowOne winter day in four cities",
    ]);
    expect(rows.map((row) => row.querySelector("img")?.getAttribute("src"))).toEqual([
      expect.stringContaining(SET.id),
      expect.stringContaining(FIRST_ALBUM.id),
    ]);
    for (const row of rows) expect(row).toHaveAttribute("aria-checked", "false");
    expect(album.mock.calls.every(([action]) => action === "status")).toBe(true); // nothing plays or loads by itself

    await user.click(radio(dialog, SET.title));
    expect(album).toHaveBeenCalledWith("play", { albumID: SET.id });
    const player = await screen.findByRole("region", { name: `${SET.title} player` });
    expect(within(player).getByRole("img", { name: SET.title })).toHaveAttribute(
      "src",
      expect.stringContaining(SET.id),
    );
    const tracks = within(player).getByRole("combobox", { name: "Choose album track" });
    await waitFor(() => expect(within(tracks).getAllByRole("option")).toHaveLength((lists[SET.id]?.length ?? 0) + 1));
    expect(
      within(tracks)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([`${SET.title} · Album`, "We're Not Alone", "Bounce"]);
    const credit = within(player).getByRole("link", { name: "Latent Heinzels" });
    expect(credit).toHaveAttribute("href", "https://latent-heinzels.com/stay-close-until-we-see-the-light/movie/1/");
    expect(credit).toHaveAttribute("title", "Open this track's page");

    const again = await reopen(user);
    expect(radio(again, SET.title)).toHaveAttribute("aria-checked", "true");
    expect(radio(again, FIRST_ALBUM.title)).toHaveAttribute("aria-checked", "false");
    await user.click(radio(again, FIRST_ALBUM.title));
    expect(album).toHaveBeenLastCalledWith("play", { albumID: FIRST_ALBUM.id });
    expect(await screen.findByRole("region", { name: `${FIRST_ALBUM.title} player` })).toBeVisible();
    expect(screen.queryByRole("region", { name: `${SET.title} player` })).toBeNull();
  });

  it("shows the album just picked while the host still loads it, without the last one's track", async () => {
    let finish = () => {};
    let waiting = Promise.resolve();
    host(FIRST_ALBUM.id, () => waiting);
    const { user, dialog } = await open();
    await user.click(radio(dialog, FIRST_ALBUM.title));
    await screen.findByText("Playing · Berlin Morning");
    waiting = new Promise((resolve) => {
      finish = resolve;
    });
    await user.click(radio(await reopen(user), SET.title));
    const player = await screen.findByRole("region", { name: `${SET.title} player` });
    expect(within(player).queryByText(/Berlin Morning/)).toBeNull();
    act(() => finish());
    expect(await within(player).findByText("Playing · We're Not Alone")).toBeInTheDocument();
    // Picked as an album, it shows its cover, not its first track's poster.
    expect(within(player).getByRole("img", { name: SET.title })).toBeInTheDocument();
  });

  it("offers only the first album in an app from before there were two, with the words that app knows", async () => {
    const album = vi.fn(async (_action: AlbumAction, _options?: unknown) => downloading);
    vi.stubGlobal("heinzelDesktop", { album });
    const { user, dialog } = await open();
    expect(within(dialog).queryByRole("radio", { name: /Stay Close/ })).toBeNull();
    await user.click(radio(dialog, FIRST_ALBUM.title));
    expect(album).toHaveBeenLastCalledWith("play");
  });

  it("offers no album in a plain browser", async () => {
    const { dialog } = await open();
    expect(within(dialog).getAllByRole("radio")).toHaveLength(1);
  });
});

it("uses native album state and transport in the collapsed rail without starting ordinary audio", async () => {
  let status = downloading;
  const album = vi.fn(async (action: AlbumAction) => {
    if (action === "toggle") status = { ...status, playing: !status.playing };
    return status;
  });
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  const dock = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
  expect(dock).not.toBeVisible();
  await user.click(await screen.findByRole("button", { name: `Pause ${ALBUM_TITLE}` }));
  expect(await screen.findByRole("button", { name: `Play ${ALBUM_TITLE}` })).toBeInTheDocument();
  expect(status.playing).toBe(false);
  expect(soundState()).toMatchObject({ albumSelected: true, playing: false });
  await user.click(screen.getByRole("button", { name: `Play ${ALBUM_TITLE}` }));
  expect(await screen.findByRole("button", { name: `Pause ${ALBUM_TITLE}` })).toBeInTheDocument();
  expect(status.playing).toBe(true);
  expect(soundState()).toMatchObject({ albumSelected: true, playing: false });
  expect(album.mock.calls.filter(([action]) => action === "toggle")).toHaveLength(2);
  expect(album).not.toHaveBeenCalledWith("pausePlayback");
  expect(document.querySelector("iframe")).toBeNull();
  status = { ...status, playing: false };
  act(() => window.dispatchEvent(new Event("heinzel-album-change")));
  expect(await screen.findByRole("button", { name: `Play ${ALBUM_TITLE}` })).toBeInTheDocument();
});

it("returns a popped-out album to the dock on explicit album selection", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user } = await open();
  const dock = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  await user.keyboard("{Escape}");
  await user.click(within(dock).getByRole("button", { name: "Pop the player out of the sidebar" }));
  expect(dock).toHaveAttribute("data-dock", "floating");
  expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "null")).toMatchObject({ docked: false });
  await user.click(screen.getByRole("button", { name: /^Choose a soundscape/ }));
  await user.click(
    within(screen.getByRole("dialog", { name: "Sound" })).getByRole("radio", {
      name: /Dreaming of Electric Snow/,
    }),
  );
  expect(dock).toHaveAttribute("data-dock", "docked");
  expect(JSON.parse(localStorage.getItem("hz.sound.player") ?? "null")).toMatchObject({ docked: true });
  expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
  expect(album).toHaveBeenCalledWith("play");
});

it("restores native status in the dock and keeps the reopened picker for sources", async () => {
  let status = downloading;
  const album = vi.fn(async (_action: AlbumAction) => status);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await waitFor(() =>
    expect(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ })).toHaveAttribute(
      "aria-checked",
      "true",
    ),
  );
  expect(within(dialog).getByRole("radio", { name: /Singularity/ })).toHaveAttribute("aria-checked", "false");
  expect(within(dialog).queryByRole("progressbar")).toBeNull();
  expect(within(dialog).queryByRole("button", { name: "Pause Album" })).toBeNull();
  const dock = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  expect(dock).toHaveAttribute("data-dock", "docked");
  const credit = within(dock).getByRole("link", { name: "Latent Heinzels" });
  expect(credit).toHaveAttribute("href", "https://latent-heinzels.heinzel.team/");
  expect(credit).toHaveAttribute("rel", "noreferrer noopener");
  expect(within(dock).getByText("Playing · Berlin Morning")).toBeInTheDocument();
  expect(within(dock).getByRole("combobox", { name: "Choose album track" })).toBeInTheDocument();
  expect(within(dock).getAllByText(ALBUM_TITLE)).toHaveLength(1);
  expect(within(dock).queryByText("200 / 800 bytes")).toBeNull();
  expect(within(dock).getByRole("progressbar", { name: "Album download" })).toHaveTextContent(
    "Downloading album · 25%",
  );
  expect(within(dock).getByRole("progressbar", { name: "Album download" })).toHaveAttribute("aria-valuenow", "25");
  expect(within(dock).getByRole("progressbar", { name: "Album download" })).toHaveAttribute(
    "aria-valuetext",
    "200 of 800 bytes",
  );
  status = { ...downloading, playing: false, title: "Berlin Evening", repeatMode: "Track", verified: 7 };
  act(() => window.dispatchEvent(new Event("heinzel-album-change")));
  expect(await within(dock).findByText("Paused · Berlin Evening")).toBeInTheDocument();
  expect(within(dock).getByRole("combobox", { name: "Choose album track" })).toBeInTheDocument();
  expect(within(dock).getByRole("progressbar", { name: "Album download" })).toHaveTextContent(
    "Downloading album · 25%",
  );
  expect(within(dock).getByRole("button", { name: "Repeat: Track" })).toHaveClass("font-bold");
  await user.keyboard("{Escape}");
  await user.click(screen.getByRole("button", { name: /^Choose a soundscape/ }));
  expect(
    within(screen.getByRole("dialog", { name: "Sound" })).getByRole("radio", {
      name: /Singularity/,
    }),
  ).toBeInTheDocument();
  expect(screen.getAllByRole("progressbar", { name: "Album download" })).toHaveLength(1);
  expect(album.mock.calls.every(([action]) => action === "status")).toBe(true);
});
it("connects dock operations and keeps saving independent of playback", async () => {
  let status = downloading;
  const album = vi.fn(async (action: AlbumAction) => {
    if (action === "toggle") status = { ...status, playing: !status.playing };
    if (action === "pauseDownload") status = { ...status, phase: "paused" };
    if (action === "resumeDownload") status = { ...status, phase: "downloading" };
    if (action === "cancelDownload") status = { ...status, phase: "cancelled" };
    return status;
  });
  vi.stubGlobal("heinzelDesktop", { album });
  const { user } = await open();
  const dock = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  for (const [name, action] of [
    ["Previous track", "previous"],
    ["Next track", "next"],
    ["Repeat: Album", "repeat"],
  ]) {
    await user.click(within(dock).getByRole("button", { name }));
    expect(album).toHaveBeenCalledWith(action);
  }
  await user.click(within(dock).getByRole("button", { name: "Pause Album" }));
  expect(await within(dock).findByRole("progressbar", { name: "Album download" })).toHaveTextContent(
    /Downloading album ·/,
  );
  await user.click(within(dock).getByRole("button", { name: "Play Album" }));
  await user.click(within(dock).getByRole("button", { name: "Pause download" }));
  expect(await within(dock).findByText("Playing · Berlin Morning")).toBeInTheDocument();
  await user.click(await within(dock).findByRole("button", { name: "Resume download" }));
  expect(album).toHaveBeenCalledWith("resumeDownload");
  await user.click(await within(dock).findByRole("button", { name: "Cancel download (keep verified files)" }));
  expect(album).toHaveBeenCalledWith("cancelDownload");
  expect(await within(dock).findByText("Playing · Berlin Morning")).toBeInTheDocument();
  expect(within(dock).getByText("Album download cancelled")).toBeInTheDocument();
});
it("leaves ordinary Sound controls alone without the capability", async () => {
  const { dialog } = await open();
  expect(within(dialog).getByRole("button", { name: "Play Singularity" })).toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "Open video" })).toBeNull();
});

it("uses play for the first track and waits for the actual native pause before ordinary playback", async () => {
  let status: AlbumSnapshot = { ...downloading, title: "", playing: false, phase: "idle" };
  let finishPause: (() => void) | undefined;
  const album = vi.fn(async (action: AlbumAction) => {
    if (action === "play") status = { ...status, title: "Berlin Morning", playing: true, phase: "downloading" };
    if (action === "pausePlayback") {
      await new Promise<void>((resolve) => {
        finishPause = resolve;
      });
      status = { ...status, playing: false };
    }
    return status;
  });
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
  expect(album).toHaveBeenCalledWith("play");
  expect(album).not.toHaveBeenCalledWith("toggle");
  const dock = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  expect(dock).toHaveAttribute("data-dock", "docked");
  expect(within(dock).getByRole("progressbar", { name: "Album download" })).toHaveTextContent(/Downloading album ·/);
  expect(screen.queryByRole("button", { name: /^Download$/ })).toBeNull();
  act(() => resume("singularity"));
  expect(soundState()).toMatchObject({ playing: false, albumSelected: true });
  await user.click(screen.getByRole("button", { name: /^Choose a soundscape/ }));
  const reopened = screen.getByRole("dialog", { name: "Sound" });
  await user.click(within(reopened).getByRole("radio", { name: /Singularity/ }));
  expect(album).toHaveBeenCalledWith("pausePlayback");
  expect(soundState()).toMatchObject({ playing: false, albumSelected: true });
  await act(async () => finishPause?.());
  await waitFor(() =>
    expect(soundState()).toMatchObject({ playing: true, soundscape: "singularity", albumSelected: false }),
  );
  expect(reopened).not.toBeInTheDocument();
  expect(album).toHaveBeenCalledWith("pausePlayback");
  expect(soundState()).toMatchObject({ playing: true, soundscape: "singularity", albumSelected: false });
  expect(within(reopened).queryByRole("link", { name: "Latent Heinzels" })).toBeNull();
});

it("plays and resumes ordinary audio without spending activation on an inactive album", async () => {
  const album = vi.fn(async (_action: AlbumAction) => ({
    ...downloading,
    phase: "idle" as const,
    title: "",
    playing: false,
  }));
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("button", { name: "Play Singularity" }));
  await waitFor(() => expect(soundState()).toMatchObject({ playing: true, albumSelected: false }));
  await user.click(within(dialog).getByRole("button", { name: "Pause Singularity" }));
  await user.click(within(dialog).getByRole("button", { name: "Play Singularity" }));
  expect(soundState()).toMatchObject({ playing: true, albumSelected: false });
  expect(album.mock.calls.every(([action]) => action === "status")).toBe(true);
});

it("does not start ordinary audio when native playback has not actually paused", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  await user.click(screen.getByRole("button", { name: /^Choose a soundscape/ }));
  const reopened = screen.getByRole("dialog", { name: "Sound" });
  await user.click(within(reopened).getByRole("radio", { name: /Singularity/ }));
  await waitFor(() => expect(album).toHaveBeenCalledWith("pausePlayback"));
  expect(soundState()).toMatchObject({ playing: false, albumSelected: true });
});

it("hides the album player without touching playback or saving", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user } = await open();
  const dock = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  await user.click(within(dock).getByRole("button", { name: "Hide the player (sound keeps playing)" }));
  expect(dock).not.toBeVisible();
  expect(dock).toBeInTheDocument();
  expect(soundState()).toMatchObject({ albumSelected: true });
  for (const action of ["pausePlayback", "releasePlayback", "pauseDownload", "cancelDownload"] as const)
    expect(album).not.toHaveBeenCalledWith(action);
});

it.each(["idle", "ready", "failed", "paused"] as const)(
  "does not restore a named %s native status on load or remount",
  async (phase) => {
    vi.stubGlobal("heinzelDesktop", {
      album: vi.fn(async () => ({ ...downloading, phase, playing: false, verified: 0, total: 0 })),
    });
    const { view } = await open();
    await waitFor(() => expect(soundState().albumSelected).toBe(false));
    expect(screen.queryByRole("region", { name: `${ALBUM_TITLE} player` })).toBeNull();
    view.unmount();
    resetSound();
    await open();
    expect(soundState().albumSelected).toBe(false);
    expect(screen.queryByRole("region", { name: `${ALBUM_TITLE} player` })).toBeNull();
  },
);

it.each([true, false])("has one upper band link when docked=%s", async (docked) => {
  vi.stubGlobal("heinzelDesktop", { album: vi.fn(async () => downloading) });
  await open();
  act(() => setDocked(docked));
  const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const links = within(player).getAllByRole("link", { name: "Latent Heinzels" });
  expect(links).toHaveLength(1);
  expect(links[0]?.parentElement).toHaveClass("text-xs");
  expect(links[0]?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  expect(within(player).queryByRole("button", { name: "Open video" })).toBeNull();
});
it.each(["Off", "Album", "Track"] as const)("labels and styles repeat %s", async (repeatMode) => {
  vi.stubGlobal("heinzelDesktop", { album: vi.fn(async () => ({ ...downloading, repeatMode })) });
  await open();
  const button = await screen.findByRole("button", { name: `Repeat: ${repeatMode}` });
  expect(button).toHaveClass(repeatMode === "Off" ? "[&_svg]:stroke-[1.75]" : "[&_svg]:stroke-[3]");
  expect(button.querySelector("svg")).not.toBeNull();
});

it("routes album volume to the host and keeps transport playing at zero", async () => {
  let status = { ...downloading, volume: 0.5, effectiveGain: 0.5, muted: false };
  const album = vi.fn(async (action: AlbumAction, options?: { gain: number }) => {
    if (action === "volume" && options) status = { ...status, volume: options.gain, effectiveGain: options.gain };
    return status;
  });
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  const speaker = await screen.findByRole("button", { name: "Choose a soundscape · Playing" });
  expect(speaker.querySelector(".lucide-volume-2")).not.toBeNull();
  await user.click(speaker);
  const slider = screen.getByRole("slider", { name: "Volume" });
  fireEvent.keyDown(slider, { key: "Home" });
  await waitFor(() => expect(album).toHaveBeenCalledWith("volume", { gain: 0 }));
  const muted = await screen.findByRole("button", { name: "Choose a soundscape · Playing · Muted" });
  expect(muted.querySelector(".lucide-volume-x")).not.toBeNull();
  expect(slider).toBeVisible();
  expect(status.playing).toBe(true);
  fireEvent.change(slider, { target: { value: "65" } });
  await waitFor(() => expect(album).toHaveBeenCalledWith("volume", { gain: 0.65 }));
  expect(await screen.findByRole("button", { name: "Choose a soundscape · Playing" })).toBeInTheDocument();
});

it("places the track picker between Next and Repeat and seeks the selected track while downloading", async () => {
  const album = vi.fn(async () => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  await open();
  const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const controls = within(player).getByRole("group", { name: "Album playback" });
  const picker = within(controls).getByRole("combobox", { name: "Choose album track" });
  expect(picker.parentElement?.previousElementSibling).toBe(
    within(controls).getByRole("button", { name: "Next track" }),
  );
  expect(picker.parentElement?.nextElementSibling).toBe(
    within(controls).getByRole("button", { name: "Repeat: Album" }),
  );
  fireEvent.change(within(player).getByRole("slider", { name: "Seek in track" }), { target: { value: "65" } });
  expect(album).toHaveBeenCalledWith("seek", { trackID: "berlin-morning", seconds: 65 });
  // The native hosts accept a trusted change on this marked menu as the user's input (raws4).
  expect(picker).toHaveAttribute("data-album-track");
  fireEvent.change(picker, { target: { value: "berlin-evening" } });
  expect(album).toHaveBeenCalledWith("select", { trackID: "berlin-evening" });
});

it("opens the inline picker from a widget and displays a routed track without starting playback", async () => {
  const album = vi.fn(async (_action: AlbumAction) => ({ ...downloading, playing: false, phase: "ready" as const }));
  vi.stubGlobal("heinzelDesktop", { album });
  await open();
  const request = (picker: boolean) => new CustomEvent("heinzel-album-dock", { detail: { picker }, cancelable: true });
  act(() => expect(window.dispatchEvent(request(true))).toBe(false));
  const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const row = await within(player).findByRole("button", { name: "Berlin Evening" });
  // A row grows with a wrapped title instead of overlapping the next one, and every title starts at the same edge.
  expect(row).toHaveClass("h-auto", "min-h-8", "justify-start", "whitespace-normal");
  expect(row).not.toHaveClass("h-8", "justify-center");
  // Only the list scrolls: "Done" stays, and a partly visible row fades out rather than being cut.
  expect(row.parentElement).toHaveClass("overflow-y-auto", "pb-6");
  expect(within(player).getByRole("button", { name: "Done" }).closest("[data-track-list]")).toBeNull();
  act(() => expect(window.dispatchEvent(request(false))).toBe(false));
  expect(within(player).queryByRole("group", { name: "Tracks" })).toBeNull();
  expect(within(player).getByText("Berlin Morning", { selector: "p" })).toBeInTheDocument();
  expect(album.mock.calls.every(([action]) => action === "status" || action === "catalog")).toBe(true);
});

it("follows widget playback while hidden and shows it when brought back", async () => {
  let status = downloading;
  const album = vi.fn(async (_action: AlbumAction) => status);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user } = await open();
  const card = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  await user.click(within(card).getByRole("button", { name: "Hide the player (sound keeps playing)" }));
  status = { ...status, playing: true, positionSeconds: 27 };
  act(() => window.dispatchEvent(new Event("heinzel-album-widget-playback")));
  await waitFor(() =>
    expect(within(card).getByRole("slider", { name: "Seek in track", hidden: true })).toHaveValue("27"),
  );
  expect(card).not.toBeVisible();
  await user.click(screen.getByRole("button", { name: "Show the player" }));
  expect(card).toBeVisible();
  expect(within(card).getByRole("button", { name: "Pause Album" })).toBeInTheDocument();
  expect(album).not.toHaveBeenCalledWith("play");
  expect(album).not.toHaveBeenCalledWith("toggle");
});

it("shows the full truncated track name on hover and on keyboard focus (q95ko)", async () => {
  const long = "Paris Interlude: Afternoon to Evening, Along the Seine";
  const album = vi.fn(async () => ({ ...downloading, title: long }));
  vi.stubGlobal("heinzelDesktop", { album });
  await open();
  const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const name = await within(player).findByText(long, { selector: "p" });
  expect(name).toHaveClass("truncate");
  expect(name).toHaveAttribute("title", long);
  expect(name).toHaveAttribute("tabindex", "0");
  expect(name.className).toMatch(/(^| )focus:whitespace-normal/);
  expect(name.className).toMatch(/hover:whitespace-normal/);
});

it("anchors the speaker's Sound popover in the window, never in the dock slot, collapsed or expanded (xccg5, ylm0k)", async () => {
  const album = vi.fn(async () => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const speaker = () => screen.getByRole("button", { name: /^Choose a soundscape/ });
  const outsideSlots = (element: HTMLElement) =>
    expect([...document.querySelectorAll("[data-sound-dock]")].some((slot) => slot.contains(element))).toBe(false);

  await user.click(screen.getByRole("button", { name: "Collapse navigation" }));
  await user.click(speaker());
  const collapsed = await screen.findByRole("dialog", { name: "Sound" });
  outsideSlots(collapsed);
  expect(collapsed).toHaveClass("fixed");
  expect(within(collapsed).getByRole("slider", { name: /volume/i })).toBeInTheDocument();
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();

  await user.click(screen.getByRole("button", { name: "Expand navigation" }));
  await user.click(speaker());
  const expanded = await screen.findByRole("dialog", { name: "Sound" });
  outsideSlots(expanded);
  expect(expanded).toHaveClass("fixed");
  expect(within(expanded).getByRole("slider", { name: /volume/i })).toBeInTheDocument();
});

it("enters and leaves full screen on the artwork without restarting playback (myc3g)", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const full = within(player).getByRole("button", { name: "Full screen" });
  expect(full).toHaveAttribute("title", "Full screen");
  const stage = full.closest("[data-player-stage]") as HTMLElement;
  expect(stage).toContainElement(player.querySelector("img"));
  const image = player.querySelector("img");
  const calls = album.mock.calls.length;
  // jsdom has no Fullscreen API: the stage fills the window itself and Escape or the same button leave it.
  await user.click(full);
  expect(stage).toHaveAttribute("data-fullscreen", "true");
  expect(within(player).getByRole("button", { name: "Exit full screen" })).toHaveAttribute("title", "Exit full screen");
  expect(player.querySelector("img")).toBe(image);
  await user.keyboard("{Escape}");
  expect(stage).not.toHaveAttribute("data-fullscreen");
  await user.click(within(player).getByRole("button", { name: "Full screen" }));
  await user.click(within(player).getByRole("button", { name: "Exit full screen" }));
  expect(stage).not.toHaveAttribute("data-fullscreen");
  expect(player.querySelector("img")).toBe(image);
  // No transport command: playback goes on at the same position.
  expect(album.mock.calls.slice(calls).every(([action]) => action === "status")).toBe(true);
});

it("uses the browser's element full screen where it exists (myc3g)", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const request = vi.fn(async function (this: HTMLElement) {
    Object.defineProperty(document, "fullscreenElement", { value: this, configurable: true });
    document.dispatchEvent(new Event("fullscreenchange"));
  });
  const exit = vi.fn(async () => {
    Object.defineProperty(document, "fullscreenElement", { value: null, configurable: true });
    document.dispatchEvent(new Event("fullscreenchange"));
  });
  Object.defineProperty(HTMLElement.prototype, "requestFullscreen", { value: request, configurable: true });
  Object.defineProperty(document, "exitFullscreen", { value: exit, configurable: true });
  try {
    const { user, dialog } = await open();
    await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
    const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
    await user.click(within(player).getByRole("button", { name: "Full screen" }));
    expect(request).toHaveBeenCalledTimes(1);
    expect(request.mock.contexts[0]).toHaveAttribute("data-player-stage");
    await user.click(await within(player).findByRole("button", { name: "Exit full screen" }));
    expect(exit).toHaveBeenCalledTimes(1);
    expect(await within(player).findByRole("button", { name: "Full screen" })).toBeInTheDocument();
  } finally {
    Reflect.deleteProperty(HTMLElement.prototype, "requestFullscreen");
    Reflect.deleteProperty(document, "exitFullscreen");
    Reflect.deleteProperty(document, "fullscreenElement");
  }
});

it("rounds the artwork concentric with the card when docked and when floating (8n26m)", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const { user, dialog } = await open();
  await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
  const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
  const stage = () => player.querySelector("[data-player-stage]") as HTMLElement;
  expect(player).toHaveAttribute("data-dock", "docked");
  // Inset from the panel's edges and clipped with its own continuous radius: no square corners in the sidebar.
  expect(stage()).toHaveClass("overflow-hidden", "rounded-lg");
  expect(stage().parentElement).toHaveClass("px-2", "pt-2");
  await user.click(within(player).getByRole("button", { name: "Pop the player out of the sidebar" }));
  expect(player).toHaveAttribute("data-dock", "floating");
  // The 12px card corner minus a 4px inset gives the 8px art corner.
  expect(stage()).toHaveClass("overflow-hidden", "rounded-lg");
  expect(stage().parentElement).toHaveClass("px-1", "pt-1");
});

describe("the current track title follows real playback (x1oma)", () => {
  const second = {
    ...downloading,
    title: "Berlin Evening",
    media: { ...downloading.media, selectedTrackID: "berlin-evening" },
  } as AlbumSnapshot;
  const title = (player: HTMLElement, name: string) => within(player).findByText(name, { selector: "p" });

  it("shows the playing track after the album is picked from the speaker, and after Next", async () => {
    let status: AlbumSnapshot = { ...downloading, playing: false, active: false };
    const album = vi.fn(async (action: AlbumAction) => {
      if (action === "play") status = { ...downloading, playing: true, active: true };
      if (action === "next") status = { ...second, playing: true, active: true };
      return status;
    });
    vi.stubGlobal("heinzelDesktop", { album });
    const { user, dialog } = await open();
    await user.click(within(dialog).getByRole("radio", { name: /Dreaming of Electric Snow/ }));
    const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
    expect(await title(player, "Berlin Morning")).toBeInTheDocument();
    await user.click(within(player).getByRole("button", { name: "Next track" }));
    expect(await title(player, "Berlin Evening")).toBeInTheDocument();
  });

  it("shows the restored track on start, paused too, and a track changed by the widget or system player", async () => {
    let status: AlbumSnapshot = { ...downloading, playing: true, active: true, albumArtwork: true };
    const album = vi.fn(async () => status);
    vi.stubGlobal("heinzelDesktop", { album });
    await open();
    const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
    expect(await title(player, "Berlin Morning")).toBeInTheDocument();
    status = { ...second, playing: false, active: true, albumArtwork: false };
    act(() => window.dispatchEvent(new Event("heinzel-album-change")));
    expect(await title(player, "Berlin Evening")).toBeInTheDocument();
    expect(within(player).getByRole("button", { name: "Play Album" })).toBeInTheDocument();
    // The host now shows this track's art too, not the album cover the session started with.
    await waitFor(() => expect(soundState().albumCover).toBe(false));
  });
});

describe("Share in the player header (q0h28)", () => {
  const playing = async () => {
    const album = vi.fn(async (_action: AlbumAction) => downloading);
    return album;
  };
  const header = (player: HTMLElement) => player.querySelector("header") as HTMLElement;

  it("puts Share, pop-out and close in one row on the album title's line, the byline full width below", async () => {
    vi.stubGlobal("heinzelDesktop", { album: await playing() });
    await open();
    const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
    const top = header(player).querySelector("[data-player-title-row]") as HTMLElement;
    const byline = header(player).querySelector("[data-player-byline-row]") as HTMLElement;
    expect(within(top).getByText(ALBUM_TITLE)).toBeInTheDocument();
    const chrome = top.querySelector("[data-pane-chrome]") as HTMLElement;
    const names = within(chrome)
      .getAllByRole("button")
      .map((button) => button.getAttribute("aria-label"));
    expect(names).toEqual(["Share", "Pop the player out of the sidebar", "Hide the player (sound keeps playing)"]);
    // One row: the controls never wrap under each other.
    expect(chrome).toHaveClass("flex-nowrap");
    expect(within(chrome).getByRole("button", { name: "Share" })).toHaveAttribute("title", "Share");
    // The byline has the card's full width: nothing else shares its row.
    expect(within(byline).getByText(/Latent Heinzels/)).toBeInTheDocument();
    expect(within(byline).queryAllByRole("button")).toEqual([]);
  });

  it("hands the current track's page to the native host's share sheet", async () => {
    const share = vi.fn(async () => true);
    vi.stubGlobal("heinzelDesktop", { album: await playing(), share });
    const { user } = await open();
    const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
    await user.click(within(player).getByRole("button", { name: "Share" }));
    expect(share).toHaveBeenCalledWith({
      title: "Berlin Morning",
      url: "https://soundcloud.com/latentheinzels/berlin-morning-riemanns",
    });
  });

  it("uses the browser's share sheet, else copies the link and says so", async () => {
    vi.stubGlobal("heinzelDesktop", { album: await playing() });
    const webShare = vi.fn(async () => {});
    Object.defineProperty(navigator, "share", { value: webShare, configurable: true });
    const { user } = await open();
    const player = await screen.findByRole("region", { name: `${ALBUM_TITLE} player` });
    await user.click(within(player).getByRole("button", { name: "Share" }));
    expect(webShare).toHaveBeenCalledWith({
      title: "Berlin Morning",
      url: "https://soundcloud.com/latentheinzels/berlin-morning-riemanns",
    });
    Reflect.deleteProperty(navigator, "share");
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await user.click(within(player).getByRole("button", { name: "Share" }));
    expect(writeText).toHaveBeenCalledWith("https://soundcloud.com/latentheinzels/berlin-morning-riemanns");
    expect(await screen.findByRole("status", { name: "Link copied" })).toHaveTextContent("Link copied");
    Reflect.deleteProperty(navigator, "clipboard");
  });
});

it("keeps the adopted album picker in its card and restores the ordinary selector on return", async () => {
  const album = vi.fn(async (_action: AlbumAction) => downloading);
  vi.stubGlobal("heinzelDesktop", { album });
  const frame = document.createElement("iframe");
  document.body.append(frame);
  const local = frame.contentDocument;
  if (!local) throw new Error("Missing presentation document");
  const container = document.createElement("div");
  document.body.append(container);
  const view = render(<AlbumControls showCover={false} showTrackPicker={false} onDismissTrackPicker={() => {}} />, {
    container,
  });
  try {
    await waitFor(() => expect(within(container).getByRole("combobox")).toBeEnabled());
    act(() => {
      local.body.append(container);
      within(container).getByRole("combobox").focus();
      window.dispatchEvent(new Event(ALBUM_SURFACE_CHANGE));
    });
    const trigger = within(container).getByRole("button", { name: "Choose album track" });
    expect(trigger).toHaveAttribute("title", "Choose album track");
    expect(local.activeElement).toBe(trigger);
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    const list = within(container).getByRole("group", { name: "Tracks" });
    const selected = within(list).getByRole("button", { name: "Berlin Morning" });
    expect(local.activeElement).toBe(selected);
    fireEvent.keyDown(selected, { key: "End" });
    const last = within(list).getByRole("button", { name: "Berlin Evening" });
    expect(local.activeElement).toBe(last);
    fireEvent.click(last);
    expect(album).toHaveBeenCalledWith("select", { trackID: "berlin-evening" });
    expect(local.activeElement).toBe(trigger);
    fireEvent.click(trigger);
    fireEvent.keyDown(within(container).getByRole("group", { name: "Tracks" }), { key: "Escape" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    act(() => {
      document.body.append(container);
      trigger.focus();
      window.dispatchEvent(new Event(ALBUM_SURFACE_CHANGE));
    });
    expect(within(container).getByRole("combobox")).toHaveFocus();
  } finally {
    view.unmount();
    frame.remove();
    container.remove();
  }
});

function SurfaceFixture() {
  const card = useRef<HTMLElement>(null);
  const album = useAlbumSurface(card, true, true);
  return (
    <>
      <div data-native-browser-surface="" />
      {createPortal(
        <section aria-label="Album player" ref={card} data-dock="floating">
          <button type="button">Album control</button>
        </section>,
        album,
      )}
    </>
  );
}

it("moves the same focused album control only while covering the native browser and after pointer capture ends", async () => {
  const request = vi.fn(async ({ action }: { action: string }) => (action === "prepare" ? "album-fixture" : undefined));
  vi.stubGlobal("heinzelDesktop", { albumSurface: request });
  const frame = document.createElement("iframe");
  document.body.append(frame);
  const local = frame.contentWindow;
  if (!local) throw new Error("Missing presentation window");
  const open = vi.spyOn(window, "open").mockReturnValue(local);
  const view = render(<SurfaceFixture />);
  try {
    const card = screen.getByRole("region", { name: "Album player" });
    const control = within(card).getByRole("button", { name: "Album control" });
    const browser = view.container.querySelector("[data-native-browser-surface]") as HTMLElement;
    const area = vi.spyOn(browser, "getBoundingClientRect").mockReturnValue(new DOMRect(300, 0, 400, 500));
    vi.spyOn(card, "getBoundingClientRect").mockReturnValue(new DOMRect(15, 20, 200, 300));
    control.focus();
    const update = () =>
      act(async () => {
        window.dispatchEvent(new Event("resize"));
        await new Promise((resolve) => requestAnimationFrame(resolve));
      });
    await update();
    expect(request).not.toHaveBeenCalled();
    expect(control).toHaveFocus();

    fireEvent(control, new Event("gotpointercapture", { bubbles: true }));
    area.mockReturnValue(new DOMRect(170, 0, 400, 500));
    await update();
    expect(request).not.toHaveBeenCalled();
    fireEvent(control, new Event("lostpointercapture", { bubbles: true }));
    await waitFor(() =>
      expect(request).toHaveBeenCalledWith({
        action: "layout",
        bounds: { x: 15, y: 20, width: 200, height: 300 },
        takeFocus: true,
      }),
    );
    expect(local.document.activeElement).toBe(control);
    expect(open).toHaveBeenCalledOnce();

    fireEvent(control, new Event("gotpointercapture", { bubbles: true }));
    area.mockReturnValue(new DOMRect(300, 0, 400, 500));
    await update();
    expect(control.ownerDocument).toBe(local.document);
    fireEvent(control, new Event("lostpointercapture", { bubbles: true }));
    await waitFor(() => expect(control.ownerDocument).toBe(document));
    expect(control).toHaveFocus();
    expect(request).toHaveBeenCalledWith({ action: "close" });
  } finally {
    view.unmount();
    frame.remove();
    open.mockRestore();
  }
});
