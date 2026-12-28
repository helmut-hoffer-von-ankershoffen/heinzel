import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const oscillator = () => ({
  onended: null as (() => void) | null,
  type: "sine",
  frequency: { setValueAtTime: vi.fn() },
  connect: vi.fn(),
  start: vi.fn(),
  stop: vi.fn(),
});
const gain = () => ({
  gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() },
  connect: vi.fn(),
});

class FakeAudioContext {
  state: AudioContextState = "suspended";
  currentTime = 1;
  destination = {} as AudioDestinationNode;
  oscillators: ReturnType<typeof oscillator>[] = [];
  resume = vi.fn(async () => {
    this.state = "running";
  });
  suspend = vi.fn(async () => {
    this.state = "suspended";
  });
  createOscillator() {
    const node = oscillator();
    this.oscillators.push(node);
    return node as unknown as OscillatorNode;
  }
  createGain() {
    return gain() as unknown as GainNode;
  }
}

function installAudio() {
  Object.defineProperty(window, "AudioContext", { configurable: true, value: FakeAudioContext });
  vi.stubGlobal("AudioContext", FakeAudioContext);
}

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

beforeEach(() => vi.resetModules());

describe("notification sound", () => {
  it("is opt-in and plays once per notice ID, even when a stream reconnects", async () => {
    installAudio();
    const sound = await import("./sound");
    expect(sound.notificationSoundEnabled()).toBe(false);
    expect(await sound.dingForNotice("notice-1")).toBe(false);
    expect(await sound.setNotificationSoundEnabled(true)).toBe(true);
    expect(sound.notificationSoundEnabled()).toBe(true);
    expect(await sound.dingForStreamEvent({ event: "changed", latest: "notice-2" })).toBe(false);
    expect(localStorage.getItem("hz.notification-sound.played")).toBeNull();
    expect(await sound.dingForStreamEvent({ event: "notice", notice: { id: "notice-2" } })).toBe(true);
    expect(await sound.dingForNotice("notice-2")).toBe(false);
  });

  it("does not replay an ID already claimed by another tab", async () => {
    installAudio();
    const sound = await import("./sound");
    await sound.setNotificationSoundEnabled(true);
    localStorage.setItem("hz.notification-sound.played", JSON.stringify(["notice-3"]));
    expect(await sound.dingForNotice("notice-3")).toBe(false);
  });

  it("consumes a new notice without sound when browser audio has not been unlocked", async () => {
    installAudio();
    const sound = await import("./sound");
    localStorage.setItem("hz.notification-sound", "on");
    expect(await sound.dingForNotice("notice-4")).toBe(false);
    expect(await sound.primeNotificationSound()).toBe(true);
    expect(await sound.dingForNotice("notice-4")).toBe(false);
  });

  it("does not sound an expired meeting after waiting for the cross-tab Web Lock", async () => {
    installAudio();
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
    const sound = await import("./sound");
    await sound.setNotificationSoundEnabled(true);
    let instant = Date.parse("2026-11-04T10:00:00Z");
    vi.spyOn(Date, "now").mockImplementation(() => instant);
    const oscillator = vi.spyOn(FakeAudioContext.prototype, "createOscillator");
    vi.stubGlobal("navigator", {
      locks: {
        request: async (_name: string, _options: object, claim: () => boolean) => {
          instant += 1000;
          return claim();
        },
      },
    });
    expect(
      await sound.dingForStreamEvent({
        event: "notice",
        notice: {
          id: "expired-meeting",
          expires: "2026-11-04T10:00:01Z",
        },
      }),
    ).toBe(false);
    expect(oscillator).not.toHaveBeenCalled();
  });

  it("does not play in a hidden tab", async () => {
    installAudio();
    const sound = await import("./sound");
    await sound.setNotificationSoundEnabled(true);
    Object.defineProperty(document, "visibilityState", { configurable: true, value: "hidden" });
    expect(await sound.dingForNotice("notice-5")).toBe(false);
    expect(localStorage.getItem("hz.notification-sound.played")).toBeNull();
  });

  it("plays once for a notice somebody asked a sound for, although the preference is off", async () => {
    installAudio();
    const looks = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    const made = vi.spyOn(FakeAudioContext.prototype, "createOscillator");
    const sound = await import("./sound");
    const come = (id: string, with_sound?: boolean) =>
      sound.dingForStreamEvent({ event: "notice", notice: { id, with_sound } });
    // Nobody has touched the page: a browser plays nothing then, and it isn't made up for later.
    expect(await come("asked-0", true)).toBe(false);
    expect(await sound.unlockNotificationSound()).toBe(true);
    expect(await come("asked-0", true)).toBe(false);
    expect(await come("asked-1", true)).toBe(true);
    expect(await come("asked-1", true)).toBe(false);
    expect(await come("plain-1")).toBe(false);
    expect(await come("plain-2", false)).toBe(false);
    looks.mockReturnValue("hidden");
    expect(await come("asked-2", true)).toBe(false);
    expect(made).toHaveBeenCalledTimes(1);
    expect(sound.notificationSoundEnabled()).toBe(false);
  });

  it("leaves the sound somebody asked for to the app around it where the page can't make it, once", async () => {
    installAudio();
    const looks = vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    const made = vi.spyOn(FakeAudioContext.prototype, "createOscillator");
    const sound = await import("./sound");
    const come = (id: string, with_sound = true) =>
      sound.dingForStreamEvent({ event: "notice", notice: { id, with_sound } }, true);
    expect(await come("app-0")).toBe("app"); // in sight, and nobody has pressed anything since it loaded
    expect(await come("app-0")).toBe(false);
    expect(await come("app-1", false)).toBe(false);
    await sound.unlockNotificationSound();
    expect(await come("app-2")).toBe(true);
    looks.mockReturnValue("hidden");
    expect(await come("app-3")).toBe("app");
    localStorage.setItem("hz.notification-sound.played", JSON.stringify(["app-4"]));
    expect(await come("app-4")).toBe(false); // another window made it
    expect(made).toHaveBeenCalledTimes(1);
  });

  it("does not wait for audio that never starts again", async () => {
    installAudio();
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    let stuck = false;
    vi.stubGlobal(
      "AudioContext",
      class extends FakeAudioContext {
        resume = vi.fn(() => {
          if (stuck) return new Promise<void>(() => undefined);
          this.state = "running";
          return Promise.resolve();
        });
      },
    );
    const sound = await import("./sound");
    await sound.unlockNotificationSound();
    stuck = true;
    vi.useFakeTimers();
    try {
      const made = sound.dingForNotice("stuck", null, true, true);
      await vi.advanceTimersByTimeAsync(1100);
      expect(await made).toBe("app");
    } finally {
      vi.useRealTimers();
    }
  });

  it("lets audio rest between two such notices, and keeps it ready for the preference", async () => {
    installAudio();
    vi.spyOn(document, "visibilityState", "get").mockReturnValue("visible");
    const contexts: FakeAudioContext[] = [];
    vi.stubGlobal(
      "AudioContext",
      class extends FakeAudioContext {
        constructor() {
          super();
          contexts.push(this);
        }
      },
    );
    const sound = await import("./sound");
    await sound.unlockNotificationSound();
    const [audio] = contexts;
    expect(audio?.state).toBe("suspended");
    expect(await sound.dingForNotice("asked-3", null, true)).toBe(true);
    expect(audio?.state).toBe("running");
    audio?.oscillators[0]?.onended?.();
    await vi.waitFor(() => expect(audio?.state).toBe("suspended"));
    await sound.setNotificationSoundEnabled(true);
    await sound.unlockNotificationSound();
    expect(audio?.state).toBe("running");
    expect(contexts).toHaveLength(1);
  });

  it("does not enable sound when the browser has no Web Audio support", async () => {
    Object.defineProperty(window, "AudioContext", { configurable: true, value: undefined });
    const sound = await import("./sound");
    expect(sound.notificationSoundAvailable()).toBe(false);
    expect(await sound.setNotificationSoundEnabled(true)).toBe(false);
    expect(sound.notificationSoundEnabled()).toBe(false);
  });
});
