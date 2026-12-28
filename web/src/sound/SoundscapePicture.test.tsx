import { render } from "@testing-library/react";
import { expect, it } from "vitest";
import type { SchemaSoundList, SchemaSoundscapeView } from "@/api/client";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { SoundscapePicture } from "./SoundscapePicture";

const stream = {
  provider: "youtube",
  video: "abcdefghijk",
  embed_url: "https://www.youtube-nocookie.com/embed/abcdefghijk",
  frame_origin: "https://www.youtube-nocookie.com",
  watch_url: "https://www.youtube.com/watch?v=abcdefghijk",
} as const;
const track = { url: "https://media.heinzel.team/one.m4a", title: "One", type: "audio/mp4", duration_seconds: 60 };

function soundscape(name: string, more: Partial<SchemaSoundscapeView> = {}): SchemaSoundscapeView {
  return {
    name,
    title: name,
    kind: "stream",
    module: "demo",
    plugin: "heinzel-demo",
    selected: false,
    effective: false,
    fade_seconds: 4,
    ...more,
  };
}

function picture(name: string, more?: Partial<SchemaSoundscapeView>): Element {
  const { container } = render(<SoundscapePicture soundscape={soundscape(name, more)} />);
  const drawn = container.firstElementChild;
  if (!drawn) throw new Error(`no picture for ${name}`);
  expect(drawn).toHaveAttribute("aria-hidden", "true");
  return drawn;
}

it("gives each known soundscape a drawing of its own, whichever plugin's name stands before it", () => {
  const names = ["claude-fm", "focus", "hyper-focus", "singularity", "fireplace", "snow"];
  const drawn = names.map((name) => picture(name, { stream }));
  for (const one of drawn) expect(one).toHaveAttribute("data-picture", "own");
  expect(new Set(drawn.map((one) => one.innerHTML)).size).toBe(names.length);
  expect(picture("acme-snow").innerHTML).toBe(picture("snow").innerHTML);
});

it("draws an unknown one by its kind, always the same, in colours its name picks", () => {
  const kinds: Partial<SchemaSoundscapeView>[] = [{ kind: "layers" }, { stream }, { tracks: [track] }];
  const drawn = kinds.map((kind) => picture("harbour", kind));
  for (const one of drawn) expect(one).toHaveAttribute("data-picture", "kind");
  expect(new Set(drawn.map((one) => one.innerHTML)).size).toBe(kinds.length);
  expect(picture("harbour", { stream }).innerHTML).toBe(drawn[1]?.innerHTML);
  expect(picture("night", { stream }).innerHTML).not.toBe(drawn[1]?.innerHTML);
});

it("has a muted speaker for off", () => {
  const drawn = picture("off", { kind: "off" });
  expect(drawn).toHaveAttribute("data-picture", "off");
  expect(drawn.querySelector(".lucide-volume-x")).toBeInTheDocument();
});

it("stands before every soundscape in the list, whose names stay as they are", async () => {
  const soundscapes = [
    soundscape("off", { kind: "off" }),
    soundscape("focus", { stream }),
    soundscape("harbour", { kind: "layers" }),
    soundscape("mixtape", { tracks: [track] }),
  ];
  const list: SchemaSoundList = {
    selected: "focus",
    effective: "focus",
    soundscapes,
    signals: {},
    volume: 50,
    follow_theme: false,
    mute_in_meetings: true,
    duck_while_typing: true,
  };
  mockApi({ ...shell, "/api/system/sound/list": list });
  const { findByRole } = renderAt("/");
  (await findByRole("button", { name: /^Choose a soundscape$/ })).click();
  const rows = [...(await findByRole("dialog", { name: "Sound" })).querySelectorAll("[role=radio]")];
  expect(rows).toHaveLength(3);
  for (const row of rows) expect(row.querySelectorAll("[data-picture]")).toHaveLength(1);
  expect(rows[0]).toHaveAccessibleName(/^focus/);
  expect(document.querySelector("iframe")).toBeNull();
});
