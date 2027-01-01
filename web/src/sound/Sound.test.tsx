import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchemaSoundList, SchemaSoundscapeView } from "@/api/client";
import { type FakeContext, fakeAudio } from "@/test/fakeAudio";
import { acmeTheme, shell, themeList } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { needsReload, page, pendingResume, rememberPagePolicy, resetPagePolicy } from "./queries";
import { duck, pause, resetSound, soundState } from "./store";
import { rememberYouTubeAccount } from "./stream";

const ORIGIN = "https://www.youtube-nocookie.com";

const off: SchemaSoundscapeView = {
  name: "off",
  title: "Off",
  kind: "off",
  module: null,
  plugin: null,
  selected: true,
  effective: true,
  fade_seconds: 4,
};
const fm: SchemaSoundscapeView = {
  name: "fixture-radio",
  title: "Fixture radio",
  kind: "stream",
  module: "system.sound",
  plugin: "heinzel",
  selected: false,
  effective: false,
  fade_seconds: 4,
  stream: {
    provider: "youtube",
    video: "abcdefghijk",
    embed_url: `${ORIGIN}/embed/abcdefghijk`,
    frame_origin: ORIGIN,
    watch_url: "https://www.youtube.com/watch?v=abcdefghijk",
  },
};
const rain: SchemaSoundscapeView = {
  name: "rain",
  title: "Rain",
  kind: "layers",
  module: "rain",
  plugin: "heinzel-rain",
  selected: false,
  effective: false,
  fade_seconds: 4,
  layers: [
    {
      url: "/sound-assets/rain/layer-0.ogg?v=1",
      licence: "CC-BY-4.0",
      attribution: "Jo Example",
      source: null,
      gain: 1,
      signal: "none",
      curve: null,
    },
  ],
};

function soundList(selected: string, overrides: Partial<SchemaSoundList> = {}): SchemaSoundList {
  return {
    selected,
    effective: selected,
    soundscapes: [off, fm, rain].map((s) => ({ ...s, selected: s.name === selected, effective: s.name === selected })),
    signals: { daypart: "morning" },
    volume: 50,
    follow_theme: false,
    mute_in_meetings: true,
    duck_while_typing: true,
    ...overrides,
  };
}

/** The API with a sound list that follows `hz system sound use`. */
function soundApi(initial: string, picked?: string, extra: Record<string, unknown> = {}) {
  let selected = initial;
  return mockApi({
    ...shell,
    ...extra,
    get "/api/system/sound/list"() {
      return soundList(selected);
    },
    get "/api/system/sound/use"() {
      selected = picked ?? selected;
      return soundList(selected);
    },
  });
}

/** Which speaker the sidebar's button shows: lucide marks its icons by class. */
const speakerIcon = () => {
  const icon = screen.getByRole("button", { name: /^Choose a soundscape$/ }).querySelector("svg");
  return [...(icon?.classList ?? [])].find((name) => /^lucide-volume/.test(name))?.replace("lucide-", "");
};

/** The mixers' own audio: the first gesture also readies one for the sound of a notice, which plays nothing here. */
const mixed = (contexts: FakeContext[]) => contexts.filter((context) => context.gains.length > 0);

/** The layers' files, for a pick that plays at once: any answer decodes in the fake audio. */
function serveLayers() {
  const answer = globalThis.fetch;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request | URL) => {
      const url = input instanceof URL ? input : new URL(input.url);
      return url.pathname.startsWith("/sound-assets/") ? new Response(url.pathname) : answer(input as Request);
    }),
  );
}

afterEach(() => {
  sessionStorage.clear();
  resetSound();
  resetPagePolicy();
  vi.restoreAllMocks();
});

const speaker = (name: RegExp) => screen.findByRole("button", { name });
const openSoundChoices = async (user: ReturnType<typeof userEvent.setup>) => {
  (await speaker(/^Choose a soundscape$/)).focus();
  await user.keyboard("{ArrowDown}");
  return screen.findByRole("dialog", { name: "Sound" });
};
const playSound = async (user: ReturnType<typeof userEvent.setup>, title: string) => {
  const dialog = screen.queryByRole("dialog", { name: "Sound" }) ?? (await openSoundChoices(user));
  await user.click(within(dialog).getByRole("button", { name: `Play ${title}` }));
};

describe("Sound", () => {
  it.each(["fixture-radio", "rain"])("offers working volume controls for %s on iPhone", async (name) => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone) AppleWebKit/605.1.15");
    soundApi(name);
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    if (name === "fixture-radio") {
      expect(within(dialog).getByText(/Use your iPhone or iPad volume buttons/)).toBeInTheDocument();
      expect(within(dialog).queryByRole("slider", { name: "Volume" })).not.toBeInTheDocument();
      expect(within(dialog).queryByRole("switch", { name: "Softer while I type" })).not.toBeInTheDocument();
    } else {
      expect(within(dialog).getByRole("slider", { name: "Volume" })).toHaveValue("50");
      expect(within(dialog).getByRole("switch", { name: "Softer while I type" })).toBeInTheDocument();
    }
  });

  it("switches from the followed theme sound to a manual contributor soundscape and plays its source", async () => {
    vi.spyOn(page, "reload").mockImplementation(() => undefined);
    const snow: SchemaSoundscapeView = {
      ...rain,
      name: "snow",
      title: "Snow",
      plugin: "heinzel-snow",
      pairs_with: ["winter"],
      layers: [
        {
          url: "/sound-assets/snow/layer-0.ogg?v=1",
          licence: "CC-BY-4.0",
          attribution: "Jo Example",
          source: null,
          gain: 1,
          signal: "none",
          curve: null,
        },
      ],
    };
    const soundscapes = [off, fm, rain, snow];
    let manual = false;
    const list = (): SchemaSoundList => ({
      ...soundList(manual ? "rain" : "off", {
        selected: manual ? "rain" : "off",
        effective: manual ? "rain" : "snow",
        follow_theme: !manual,
      }),
      soundscapes: soundscapes.map((s) => ({
        ...s,
        selected: s.name === (manual ? "rain" : "off"),
        effective: s.name === (manual ? "rain" : "snow"),
      })),
    });
    const api = mockApi({
      ...shell,
      get "/api/system/sound/list"() {
        return list();
      },
      get "/api/system/sound/use"() {
        manual = true;
        return list();
      },
    });
    const { Context, contexts } = fakeAudio();
    vi.stubGlobal("AudioContext", Context);
    const answer = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: Request | URL) => {
        const url = input instanceof URL ? input : new URL(input.url);
        if (url.pathname.startsWith("/sound-assets/")) {
          api.calls.push(new Request(url));
          return new Response(url.pathname);
        }
        return answer(input as Request);
      }),
    );

    const user = userEvent.setup();
    renderAt("/");
    const snowSpeaker = await speaker(/^Choose a soundscape$/);
    await playSound(user, "Snow");
    await waitFor(() =>
      expect(api.calls.some((call) => call.url.includes("/sound-assets/snow/layer-0.ogg"))).toBe(true),
    );
    expect(mixed(contexts)).toHaveLength(1);
    expect(mixed(contexts)[0]?.sources).toHaveLength(1);
    expect(soundState()).toMatchObject({ playing: true, started: true });

    const dialog = await screen.findByRole("dialog", { name: "Sound" });
    expect(within(dialog).getByRole("switch", { name: "Follow my theme" })).toHaveAttribute("aria-checked", "true");
    // Picking Rain keeps the picker open, switches over and plays it without a second click.
    await user.click(within(dialog).getByRole("radio", { name: /^Rain/ }));
    await waitFor(() =>
      expect(api.calls.some((call) => call.url.includes("/sound-assets/rain/layer-0.ogg"))).toBe(true),
    );
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    await openSoundChoices(user);
    expect(soundState()).toMatchObject({ playing: true, started: true, soundscape: "rain", problem: null });
    expect(mixed(contexts)[0]?.close).toHaveBeenCalledOnce();
    expect(mixed(contexts)).toHaveLength(2);
    expect(mixed(contexts)[1]?.sources).toHaveLength(1);
    const choices = await screen.findByRole("dialog", { name: "Sound" });
    await waitFor(() =>
      expect(within(choices).getByRole("switch", { name: "Follow my theme" })).toHaveAttribute("aria-checked", "false"),
    );
    expect(within(choices).getByRole("radio", { name: /^Rain/ })).toHaveAttribute("aria-checked", "true");
    expect(within(choices).getByRole("button", { name: "Pause Rain" })).toBeInTheDocument();
    expect(snowSpeaker).toBeInTheDocument();
  });

  it.each(["fixture-radio", "rain"])(
    "manual choice %s takes over from the theme, including reselecting its sound",
    async (name) => {
      vi.spyOn(page, "reload").mockImplementation(() => undefined);
      sessionStorage.clear();
      let manual = false;
      const { calls } = mockApi({
        ...shell,
        get "/api/system/sound/list"() {
          return soundList(manual ? name : "fixture-radio", {
            follow_theme: !manual,
            effective: manual ? name : "rain",
          });
        },
        get "/api/system/sound/use"() {
          manual = true;
          return soundList(name);
        },
      });
      serveLayers();
      vi.stubGlobal("AudioContext", fakeAudio().Context);
      const user = userEvent.setup();
      renderAt("/");
      await user.click(await speaker(/^Choose a soundscape$/));
      let dialog = await screen.findByRole("dialog", { name: "Sound" });
      expect(within(dialog).getByRole("radio", { name: /^Rain/ })).toHaveAttribute("aria-checked", "true");
      await user.click(
        within(dialog).getByRole("radio", { name: name === "fixture-radio" ? /^Fixture radio/ : /^Rain/ }),
      );
      await waitFor(() => expect(calls.some((call) => call.url.includes(`/system/sound/use?name=${name}`))).toBe(true));
      // Selection closes the picker. Rain plays at once; the stream's host needs another page first, which plays it after.
      expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
      dialog = await openSoundChoices(user);
      if (name === "rain") expect(soundState()).toMatchObject({ playing: true, soundscape: "rain" });
      else {
        await waitFor(() => expect(page.reload).toHaveBeenCalled());
        expect(pendingResume()).toBe("fixture-radio");
        expect(soundState().playing).toBe(false);
      }
      await waitFor(() =>
        expect(within(dialog).getByRole("switch", { name: "Follow my theme" })).toHaveAttribute(
          "aria-checked",
          "false",
        ),
      );
      expect(
        within(dialog).getByRole("radio", { name: name === "fixture-radio" ? /^Fixture radio/ : /^Rain/ }),
      ).toHaveAttribute("aria-checked", "true");
    },
  );

  it("shows the owning theme or built-in provenance beside soundscape details", async () => {
    mockApi({
      ...shell,
      "/api/system/sound/list": {
        ...soundList("off"),
        soundscapes: [off, fm, { ...rain, plugin: "heinzel-acme", pairs_with: ["acme"] }],
      },
      "/api/system/theme/list": themeList("acme", [acmeTheme]),
    });
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    expect(await within(dialog).findByText("Theme: Acme · Sounds by Jo Example")).toBeInTheDocument();
    expect(within(dialog).getByText("Built-in · Plays from YouTube")).toBeInTheDocument();
  });

  it("does not attribute an unpaired soundscape to another theme from the same plugin", async () => {
    mockApi({
      ...shell,
      "/api/system/sound/list": {
        ...soundList("off"),
        soundscapes: [off, { ...rain, plugin: "heinzel-acme", pairs_with: ["another"] }],
      },
      "/api/system/theme/list": themeList("acme", [acmeTheme]),
    });
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    expect(await within(dialog).findByText("Plugin: heinzel-acme · Sounds by Jo Example")).toBeInTheDocument();
    expect(within(dialog).queryByText(/Theme: Acme/)).not.toBeInTheDocument();
  });

  it("loads nothing of the stream's host until Play, then its player with the frame attributes it needs", async () => {
    const { calls } = soundApi("fixture-radio");
    const user = userEvent.setup();
    const { container } = renderAt("/");
    await speaker(/^Choose a soundscape$/);
    expect(document.querySelector("iframe")).toBeNull();
    expect(calls.some((call) => !call.url.startsWith(window.location.origin))).toBe(false);
    await expectAccessible(container); // before Play: axe can't look into a cross-origin frame in jsdom
    await playSound(user, "Fixture radio");
    const frame = (await screen.findByTitle("Fixture radio player")) as HTMLIFrameElement;
    expect(new URL(frame.src).origin).toBe(ORIGIN);
    expect(new URL(frame.src).searchParams.get("origin")).toBe(window.location.origin);
    expect(frame.getAttribute("referrerpolicy")).toBe("strict-origin-when-cross-origin");
    expect(frame.getAttribute("sandbox")).toBe(
      "allow-scripts allow-same-origin allow-presentation allow-popups allow-popups-to-escape-sandbox",
    );
    expect(frame.getAttribute("allow")).toBe("autoplay; encrypted-media");
    expect(frame.getAttribute("loading")).toBeNull();
    expect(screen.getByText("Plays from YouTube")).toBeInTheDocument();
    const activeDialog = await screen.findByRole("dialog", { name: "Sound" });
    expect(within(activeDialog).getByRole("button", { name: "Pause Fixture radio" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hide the player (sound keeps playing)" }));
    expect(document.querySelector("iframe")).toBe(frame); // hidden, not removed: the sound goes on
    expect(frame).not.toBeVisible();
  });

  it("does not load YouTube before Play even when this browser remembers account playback", async () => {
    rememberYouTubeAccount(true);
    const { calls } = soundApi("fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    await speaker(/^Choose a soundscape$/);
    expect(document.querySelector("iframe")).toBeNull();
    expect(calls.some((call) => !call.url.startsWith(window.location.origin))).toBe(false);
    await playSound(user, "Fixture radio");
    const frame = (await screen.findByTitle("Fixture radio player")) as HTMLIFrameElement;
    expect(new URL(frame.src).origin).toBe("https://www.youtube.com");
  });

  it("lists the default Singularity as the choice and still loads nothing of YouTube until Play", async () => {
    const singularity: SchemaSoundscapeView = {
      ...fm,
      name: "singularity",
      title: "Singularity",
      stream: {
        ...(fm.stream as NonNullable<typeof fm.stream>),
        video: "AvtStYuO79Y",
        embed_url: `${ORIGIN}/embed/AvtStYuO79Y`,
      },
    };
    const list = soundList("singularity", {
      soundscapes: [off, singularity].map((s) => ({
        ...s,
        selected: s.name === "singularity",
        effective: s.name === "singularity",
      })),
    });
    const { calls } = mockApi({ ...shell, "/api/system/sound/list": list });
    const user = userEvent.setup();
    renderAt("/");
    await speaker(/^Choose a soundscape$/);
    expect(soundState()).toMatchObject({ started: false, playing: false });
    expect(document.querySelector("iframe, video, audio")).toBeNull();
    const dialog = await openSoundChoices(user);
    expect(within(dialog).getByRole("button", { name: "Play Singularity" })).toBeInTheDocument();
    expect(document.querySelector("iframe")).toBeNull();
    expect(calls.some((call) => !call.url.startsWith(window.location.origin))).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Play Singularity" }));
    const frame = (await screen.findByTitle("Singularity player")) as HTMLIFrameElement;
    expect(frame.src).toContain("/embed/AvtStYuO79Y");
    expect(new URL(frame.src).searchParams.has("autoplay")).toBe(false);
    expect(soundState()).toMatchObject({ started: true, playing: true, soundscape: "singularity" });
  });

  it("with nothing picked, the speaker opens the choices instead of playing", async () => {
    soundApi("off");
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    const group = within(dialog).getByRole("radiogroup", { name: "Sound" });
    expect(
      within(group)
        .getAllByRole("radio")
        .map((radio) => radio.textContent),
    ).toEqual(["Fixture radioBuilt-in · Plays from YouTube", "RainPlugin: heinzel-rain · Sounds by Jo Example"]);
    expect(within(group).queryByRole("radio", { name: /^Off/ })).not.toBeInTheDocument();
    expect(soundState().playing).toBe(false);
  });

  it("chooses a soundscape without exposing the Off row or Sound on toggle", async () => {
    vi.spyOn(page, "reload").mockImplementation(() => undefined);
    sessionStorage.clear();
    const { calls } = soundApi("off", "fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    expect(within(dialog).queryByRole("switch", { name: "Sound on" })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("radio", { name: /^Off/ })).not.toBeInTheDocument();
    await user.click(within(dialog).getByRole("radio", { name: /^Fixture radio/ }));
    await waitFor(() =>
      expect(calls.some((call) => call.url.includes("/system/sound/use?name=fixture-radio"))).toBe(true),
    );
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    await openSoundChoices(user);
  });

  it("a pick plays at once, closes the picker and restores keyboard focus", async () => {
    soundApi("off", "rain");
    serveLayers();
    const { Context, contexts } = fakeAudio();
    vi.stubGlobal("AudioContext", Context);
    const user = userEvent.setup();
    renderAt("/");
    let dialog = await openSoundChoices(user);
    let rainChoice = within(dialog).getByRole("radio", { name: /^Rain/ });
    await user.click(rainChoice);
    expect(soundState()).toMatchObject({ playing: true, started: true, soundscape: "rain" }); // before the answer
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(await speaker(/^Choose a soundscape$/)).toHaveFocus();
    dialog = await openSoundChoices(user);
    rainChoice = within(dialog).getByRole("radio", { name: /^Rain/ });
    expect(within(dialog).getByRole("button", { name: "Pause Rain" })).toBeInTheDocument();
    await waitFor(() => expect(mixed(contexts)).toHaveLength(1));
    expect(speakerIcon()).toBe("volume-2");
    await user.click(within(dialog).getByRole("button", { name: "Pause Rain" }));
    expect(soundState().playing).toBe(false);
    expect(within(dialog).getByRole("button", { name: "Play Rain" })).toBeInTheDocument();
    expect(speakerIcon()).toBe("volume-x");
    await user.click(rainChoice); // the pick that is already chosen plays it again
    expect(soundState()).toMatchObject({ playing: true, soundscape: "rain" });
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(await speaker(/^Choose a soundscape$/)).toHaveFocus();
  });

  it("a click outside closes the picker and leaves the sound playing", async () => {
    soundApi("off", "rain");
    serveLayers();
    vi.stubGlobal("AudioContext", fakeAudio().Context);
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    await user.click(within(dialog).getByRole("radio", { name: /^Rain/ }));
    await user.click(document.body);
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(soundState().playing).toBe(true);
  });

  it("after a pick reloaded the page for a stream's host, the page plays it and opens the picker again", async () => {
    sessionStorage.setItem("hz.sound.resume", JSON.stringify({ name: "fixture-radio", at: Date.now() }));
    soundApi("fixture-radio");
    renderAt("/");
    expect(await screen.findByRole("dialog", { name: "Sound" })).toBeInTheDocument();
    await waitFor(() => expect(soundState()).toMatchObject({ playing: true, soundscape: "fixture-radio" }));
    expect(await screen.findByTitle("Fixture radio player")).toBeInTheDocument();
    expect(pendingResume()).toBeNull(); // once
  });

  it("in the Mac app, plays again on start what played when the app closed, and forgets it on Pause (5325r)", async () => {
    vi.stubGlobal("heinzelDesktop", { clientFlavor: "native", clientOS: "macOS" });
    try {
      soundApi("fixture-radio");
      const user = userEvent.setup();
      renderAt("/");
      await playSound(user, "Fixture radio");
      await waitFor(() =>
        expect(JSON.parse(localStorage.getItem("hz.sound.last") ?? "null")).toEqual({
          kind: "soundscape",
          name: "fixture-radio",
        }),
      );
      // The app closes and starts again: no click.
      cleanup();
      resetSound();
      renderAt("/");
      await waitFor(() => expect(soundState()).toMatchObject({ playing: true, started: true }));
      expect(await screen.findByTitle("Fixture radio player")).toBeInTheDocument();
      // Pause, from any of its buttons: the next start stays quiet.
      act(() => pause());
      await waitFor(() => expect(localStorage.getItem("hz.sound.last")).toBeNull());
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("in a browser, nothing plays on start without a click, even with a remembered soundscape", async () => {
    localStorage.setItem("hz.sound.last", JSON.stringify({ kind: "soundscape", name: "fixture-radio" }));
    soundApi("fixture-radio");
    renderAt("/");
    await speaker(/^Choose a soundscape$/);
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 50));
    });
    expect(soundState().playing).toBe(false);
  });

  it("ignores a stale or foreign resume note", async () => {
    sessionStorage.setItem("hz.sound.resume", JSON.stringify({ name: "fixture-radio", at: Date.now() - 60_000 }));
    soundApi("fixture-radio");
    renderAt("/");
    await speaker(/^Choose a soundscape$/);
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(soundState().playing).toBe(false);
  });

  it.each([
    ["Follow my theme", "follow_theme", false],
    ["Mute during meetings", "mute_in_meetings", true],
  ] as const)("saves %s and reads it back when the picker is reopened", async (label, field, initial) => {
    let saved = initial;
    const { calls } = mockApi({
      ...shell,
      "/api/system/sound/list": () => soundList("off", { [field]: saved }),
      "/api/system/config/set": (request: Request) => {
        const query = new URL(request.url).searchParams;
        expect(query.get("key")).toBe(`system.sound.${field}`);
        expect(query.get("scope")).toBe("user");
        saved = query.get("value") === "true";
        return {};
      },
    });
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await speaker(/^Choose a soundscape$/));
    let dialog = await screen.findByRole("dialog", { name: "Sound" });
    await user.click(within(dialog).getByText(label));
    await waitFor(() => expect(calls.some((call) => call.url.includes("/system/config/set"))).toBe(true));
    await waitFor(() => expect(within(dialog).getByRole("switch", { name: label })).toBeEnabled());
    await user.keyboard("{Escape}");
    await user.click(await speaker(/^Choose a soundscape$/));
    dialog = await screen.findByRole("dialog", { name: "Sound" });
    expect(within(dialog).getByRole("switch", { name: label })).toHaveAttribute("aria-checked", String(!initial));
    expect(saved).toBe(!initial);
  });

  it("the visible speaker opens sound choices from the keyboard and restores focus on Escape", async () => {
    soundApi("fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    const speakerButton = (await speaker(/^Choose a soundscape$/)) as HTMLElement;
    speakerButton.focus();
    await act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
    expect(speakerButton).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    const dialog = await screen.findByRole("dialog", { name: "Sound" });
    expect(speakerButton).toHaveAttribute("aria-expanded", "true");
    expect(within(dialog).getByRole("slider", { name: "Volume" })).toHaveValue("50");
    expect(within(dialog).getByRole("switch", { name: "Follow my theme" })).toHaveAttribute("aria-checked", "false");
    expect(within(dialog).getByRole("switch", { name: "Mute during meetings" })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Sound" })).toBeNull();
    expect(speakerButton).toHaveFocus();
  });

  it("a right-click on the speaker opens the popover too", async () => {
    soundApi("fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    await user.click(await speaker(/^Choose a soundscape$/));
    expect(await screen.findByRole("dialog", { name: "Sound" })).toBeInTheDocument();
    expect(soundState().playing).toBe(false);
  });

  it("Settings → General has the full picker with every option", async () => {
    soundApi("off");
    renderAt("/?settings=hz");
    const section = await screen.findByRole("region", { name: "Sound" });
    expect(within(section).getAllByRole("radio")).toHaveLength(2);
    expect(within(section).getByRole("switch", { name: "Softer while I type" })).toBeInTheDocument();
  });

  it("typing in the chat ducks a playing soundscape", async () => {
    // Every chat is with a Heinzel (ADR 0157): typing to it ducks the soundscape.
    const helmi = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
    soundApi("fixture-radio", undefined, {
      "/api/heinzel/session": { session_id: helmi, heinzel_id: helmi, name: "Helmi", messages: [] },
    });
    const user = userEvent.setup();
    renderAt(`/?chat=${helmi}`);
    await playSound(user, "Fixture radio");
    const input = await screen.findByRole("textbox", { name: "Message Helmi" });
    await user.type(input, "hi");
    expect(soundState().typing).toBe(true);
  });
});

describe("the page's frame origin", () => {
  it("needs a reload only when the soundscape in effect needs another frame origin than the page admits", () => {
    rememberPagePolicy(soundList("off"));
    expect(needsReload(soundList("rain"))).toBe(false);
    expect(needsReload(soundList("fixture-radio"))).toBe(true);
    resetPagePolicy();
    rememberPagePolicy(soundList("fixture-radio"));
    rememberPagePolicy(soundList("off")); // the first list decides: it is what the server served the page with
    expect(needsReload(soundList("fixture-radio"))).toBe(false);
    expect(needsReload(soundList("off"))).toBe(true);
  });

  it("picking a stream while the page admits none reloads the page", async () => {
    const reload = vi.spyOn(page, "reload").mockImplementation(() => undefined);
    soundApi("off", "fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    const dialog = await openSoundChoices(user);
    await act(async () => {
      await user.click(within(dialog).getByRole("radio", { name: /^Fixture radio/ }));
    });
    await waitFor(() => expect(reload).toHaveBeenCalled());
  });
});

describe("a layered soundscape", () => {
  /** The API, plus the audio files hz serves; `fetch` answers each with its path, which the fake decoder reads. */
  function layeredApi() {
    const api = soundApi("rain");
    const answer = globalThis.fetch;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: Request | URL) => {
        const url = input instanceof URL ? input : new URL(input.url);
        if (url.pathname.startsWith("/sound-assets/")) {
          api.calls.push(new Request(url));
          return new Response(url.pathname);
        }
        return answer(input as Request);
      }),
    );
    return api;
  }

  it("fetches nothing before Play, then mixes its layers and fades them in", async () => {
    const { Context, contexts } = fakeAudio();
    vi.stubGlobal("AudioContext", Context);
    const { calls } = layeredApi();
    const user = userEvent.setup();
    renderAt("/");
    await speaker(/^Choose a soundscape$/);
    expect(calls.some((call) => call.url.includes("/sound-assets/"))).toBe(false);
    expect(contexts).toHaveLength(0);
    await playSound(user, "Rain");
    await waitFor(() => expect(calls.some((call) => call.url.includes("/sound-assets/rain/layer-0.ogg"))).toBe(true));
    const context = mixed(contexts).at(-1) as FakeContext;
    await waitFor(() => expect(context.gains[0]?.gain.target).toBeCloseTo(0.5)); // the master, to the volume
    expect(context.sources[0]?.loop).toBe(true);
    await user.click(
      within(await screen.findByRole("dialog", { name: "Sound" })).getByRole("button", { name: "Pause Rain" }),
    );
    await waitFor(() => expect(context.gains[0]?.gain.target).toBe(0));
    await act(async () => {
      window.dispatchEvent(new CustomEvent("hz:notice", { detail: { kind: "draft" } }));
    });
    expect(context.sources).toHaveLength(1); // paused: no earcon (and this soundscape has none)
  });

  it("says so when the browser can't play layered sound, and Play can be pressed again", async () => {
    vi.stubGlobal("AudioContext", undefined);
    layeredApi();
    const user = userEvent.setup();
    renderAt("/");
    await playSound(user, "Rain");
    await waitFor(() => expect(soundState().problem).toBe("This browser can't play layered sound."));
    expect(soundState()).toMatchObject({ playing: false, started: false });
  });

  it("says so when a layer can't be loaded, and stopping while it loads is no failure", async () => {
    const { Context, contexts } = fakeAudio(() => 1000);
    vi.stubGlobal("AudioContext", Context);
    layeredApi();
    const user = userEvent.setup();
    renderAt("/");
    await playSound(user, "Rain");
    await waitFor(() => expect(soundState().problem).toBe("Rain couldn't be loaded."));
    await waitFor(() => expect(mixed(contexts).at(-1)?.close).toHaveBeenCalled());
  });
});

describe("a stream's fades", () => {
  const surfaces = ["iframe", "desktop", "desktop before first playing poll"];
  it.each(surfaces)("syncs the footer speaker with YouTube controls in the %s", async (surface) => {
    let state = surface === "desktop before first playing poll" ? 5 : 1;
    if (surface !== "iframe") {
      vi.stubGlobal("heinzelDesktop", {
        lifecycle: vi.fn(),
        player: vi.fn(async () => ({ status: "ready", ready: true, state })),
      });
    }
    try {
      soundApi("fixture-radio");
      const user = userEvent.setup();
      renderAt("/");
      await playSound(user, "Fixture radio");
      const frame = surface === "iframe" ? await screen.findByTitle<HTMLIFrameElement>("Fixture radio player") : null;
      const report = (next: number) => {
        state = next;
        if (frame) {
          act(() => {
            window.dispatchEvent(
              new MessageEvent("message", {
                data: { event: "infoDelivery", info: { playerState: next } },
                origin: ORIGIN,
                source: frame.contentWindow,
              }),
            );
          });
        }
      };
      if (frame) report(1);
      else await screen.findByRole("img", { name: "Fixture radio player" });
      expect(speakerIcon()).toBe("volume-2");
      report(2);
      await waitFor(() => expect(speakerIcon()).toBe("volume-x"));
      report(1);
      await waitFor(() => expect(speakerIcon()).toBe("volume-2"));
      await user.click(screen.getByRole("button", { name: "Pause Fixture radio" }));
      report(2);
      report(1);
      expect(speakerIcon()).toBe("volume-x");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("leaves iPhone volume to the device even when saved volume is zero, and mutes while recording voice", async () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue("Mozilla/5.0 (iPhone) AppleWebKit/605.1.15");
    mockApi({ ...shell, "/api/system/sound/list": soundList("fixture-radio", { volume: 0 }) });
    const user = userEvent.setup();
    renderAt("/");
    await playSound(user, "Fixture radio");
    const frame = (await screen.findByTitle("Fixture radio player")) as HTMLIFrameElement;
    const post = vi.spyOn(frame.contentWindow as Window, "postMessage");
    const sent = () => post.mock.calls.map(([data]) => JSON.parse(String(data)).func);
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent("message", { data: { event: "onReady" }, origin: ORIGIN, source: frame.contentWindow }),
      );
    });
    expect(sent()).toEqual(["mute", "unMute", "playVideo"]);
    post.mockClear();
    act(() => duck("voice", true));
    expect(sent()).toEqual(["mute", "playVideo"]);
    post.mockClear();
    act(() => duck("voice", false));
    expect(sent()).toEqual(["unMute", "playVideo"]);
  });

  it("is silent when the player is ready, plays, then steps its volume up, and pauses after fading out", async () => {
    soundApi("fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    await playSound(user, "Fixture radio");
    const frame = (await screen.findByTitle("Fixture radio player")) as HTMLIFrameElement;
    const post = vi.spyOn(frame.contentWindow as Window, "postMessage");
    const sent = () => post.mock.calls.map(([data, target]) => [JSON.parse(String(data)).func, target]);
    await act(async () => {
      window.dispatchEvent(
        new MessageEvent("message", { data: '{"event":"onReady"}', origin: "https://evil.example" }),
      );
    });
    expect(post).not.toHaveBeenCalled(); // another origin is not our player
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"], shouldClearNativeTimers: true });
    const clock = vi.spyOn(performance, "now").mockReturnValue(0);
    const tickAt = (elapsed: number) => {
      clock.mockReturnValue(elapsed);
      act(() => vi.advanceTimersByTime(100));
    };
    try {
      await act(async () => {
        window.dispatchEvent(
          new MessageEvent("message", { data: '{"event":"onReady"}', origin: ORIGIN, source: frame.contentWindow }),
        );
      });
      expect(sent()[0]).toEqual(["setVolume", ORIGIN]);
      expect(JSON.parse(String(post.mock.calls[0]?.[0])).args).toEqual([0]);
      expect(sent()[1]).toEqual(["playVideo", ORIGIN]);
      // The next timer callback may come late, especially when the page is in the background.
      tickAt(2_000);
      expect(JSON.parse(String(post.mock.calls.at(-1)?.[0])).args).toEqual([25]);
      tickAt(4_000);
      expect(JSON.parse(String(post.mock.calls.at(-1)?.[0])).args).toEqual([50]);
      await user.click(
        within(screen.getByRole("dialog", { name: "Sound" })).getByRole("button", { name: "Pause Fixture radio" }),
      );
      tickAt(6_000);
      expect(JSON.parse(String(post.mock.calls.at(-1)?.[0])).args).toEqual([25]);
      tickAt(8_000);
      expect(JSON.parse(String(post.mock.calls.at(-2)?.[0])).args).toEqual([0]);
      expect(sent().at(-1)).toEqual(["pauseVideo", ORIGIN]);
      expect(post.mock.calls.every((call) => (call as unknown[])[1] === ORIGIN)).toBe(true);
    } finally {
      clock.mockRestore();
      vi.useRealTimers();
    }
  }, 20_000);

  it("offers a reload when the page's CSP blocks the player", async () => {
    soundApi("fixture-radio");
    const user = userEvent.setup();
    renderAt("/");
    await playSound(user, "Fixture radio");
    await screen.findByTitle("Fixture radio player");
    const reload = vi
      .spyOn(page, "reload")
      .mockImplementationOnce(() => {
        throw new Error("reload refused");
      })
      .mockImplementation(() => undefined);
    await act(async () => {
      const event = new Event("securitypolicyviolation") as SecurityPolicyViolationEvent;
      Object.assign(event, { effectiveDirective: "frame-src", blockedURI: `${ORIGIN}/embed/abcdefghijk` });
      document.dispatchEvent(event);
    });
    expect(screen.queryByTitle("Fixture radio player")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Reload" }));
    const button = screen.getByRole("button", { name: "Reload — Refresh failed" });
    expect(button.querySelector("svg")).toHaveClass("text-bad");
    await user.click(button);
    expect(reload).toHaveBeenCalledTimes(2);
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button.querySelector("svg")).toHaveClass("motion-safe:animate-spin");
  });
});
