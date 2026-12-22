import { renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { appInUse } from "@/features/runtime/updates/work";
import { useSoundHoldsRestart } from "./inUse";

const now = vi.hoisted(() => ({ playing: false, voice: false, album: null as { playing: boolean } | null }));
vi.mock("./store", () => ({ soundState: () => now }));
vi.mock("./album", () => ({ albumState: () => now.album }));

it("holds the desktop app's own restart while a soundscape, a voice or the album plays, and not when paused", () => {
  const engine = renderHook(() => useSoundHoldsRestart());
  expect(appInUse()).toBe(false);
  now.playing = true;
  expect(appInUse()).toBe(true);
  now.playing = false;
  now.voice = true;
  expect(appInUse()).toBe(true);
  now.voice = false;
  now.album = { playing: true };
  expect(appInUse()).toBe(true);
  now.album = { playing: false };
  expect(appInUse()).toBe(false);
  now.playing = true;
  engine.unmount();
  expect(appInUse()).toBe(false);
});
