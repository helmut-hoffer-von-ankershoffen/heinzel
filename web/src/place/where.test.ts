import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { switchedOff } from "./device";
import { followWhere, freshPlace, startAgain, tellWhere, WAITS_MS, whereOf } from "./where";

const AT = "2026-12-28T12:00:00.000Z";
const measure = vi.fn();
const query = vi.fn();
const sent = vi.fn();
type AppWindow = Window & { heinzelDesktop?: unknown };

const spot = { latitude: 38.72231, longitude: -9.13934, accuracy: 30 };
const bodies: unknown[] = [];
const answers = (status = 200, said = "{}") =>
  sent.mockImplementation(async (request: Request) => {
    bodies.push(await request.json());
    return new Response(said, { status });
  });

beforeEach(() => {
  startAgain();
  sessionStorage.setItem("hz.token", "a-token");
  vi.stubGlobal("isSecureContext", true);
  vi.stubGlobal("fetch", sent);
  vi.stubGlobal("navigator", {
    ...navigator,
    geolocation: { getCurrentPosition: measure },
    permissions: { query },
  });
  query.mockResolvedValue({ state: "granted" });
  measure.mockImplementation((ok) => ok({ coords: spot, timestamp: Date.parse(AT) }));
  answers();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.clearAllMocks();
  delete (window as AppWindow).heinzelDesktop;
  localStorage.clear();
  sessionStorage.clear();
});

describe("telling hz where this device is", () => {
  it("rounds to two decimals and says nothing closer", async () => {
    expect(await tellWhere()).toBe("given");
    expect(bodies.at(-1)).toEqual({
      word: "given",
      place: { latitude: 38.72, longitude: -9.14, accuracy: 1000, at: AT },
    });
    expect(sent.mock.calls[0]?.[0].url).toMatch(/\/api\/_web\/place\/mine$/);
  });

  it("never brings up the browser's question without a press", async () => {
    query.mockResolvedValue({ state: "prompt" });
    expect(await tellWhere()).toBeNull();
    query.mockRejectedValue(new Error("not known here"));
    expect(await tellWhere()).toBeNull();
    expect(measure).not.toHaveBeenCalled();
    expect(sent).not.toHaveBeenCalled();
    expect(await tellWhere({ ask: true })).toBe("given");
  });

  it("tells a no only where a place was told before, so that it is forgotten", async () => {
    query.mockResolvedValue({ state: "denied" });
    expect(await tellWhere()).toBe("denied");
    expect(measure).not.toHaveBeenCalled();
    expect(sent).not.toHaveBeenCalled();
    query.mockResolvedValue({ state: "granted" });
    await tellWhere();
    query.mockResolvedValue({ state: "denied" });
    await tellWhere();
    await tellWhere();
    expect(bodies.slice(-2)).toEqual([expect.objectContaining({ word: "given" }), { word: "denied" }]);
    expect(sent).toHaveBeenCalledTimes(2);
  });

  it("says that an address is not secure", async () => {
    vi.stubGlobal("isSecureContext", false);
    expect(await tellWhere({ ask: true })).toBe("insecure");
  });

  it("measures nothing once it is switched off here", async () => {
    switchedOff.set(true);
    expect(await tellWhere()).toBeNull();
    expect(measure).not.toHaveBeenCalled();
  });

  it("measures nothing more once hz says that it was switched off or forgotten, until a press", async () => {
    answers(200, '{"know": false}');
    expect(await tellWhere()).toBe("given");
    expect(bodies.at(-1)).not.toHaveProperty("pressed");
    expect(await tellWhere()).toBeNull();
    expect(measure).toHaveBeenCalledTimes(1);
    answers(200, '{"know": true}');
    switchedOff.set(false); // as the button does
    expect(await tellWhere({ ask: true })).toBe("given");
    expect(bodies.at(-1)).toMatchObject({ word: "given", pressed: true });
    expect(await tellWhere()).toBe("given");
  });

  it("measures at the press and tells hz only after the switch is on again", async () => {
    let on = () => {};
    const after = new Promise<void>((resolve) => {
      on = resolve;
    });
    const told = tellWhere({ ask: true, after });
    expect(measure).toHaveBeenCalledTimes(1);
    await new Promise((resolve) => setTimeout(resolve));
    expect(sent).not.toHaveBeenCalled();
    on();
    expect(await told).toBe("given");
    expect(sent).toHaveBeenCalledTimes(1);
  });

  it("lets the app know after a press, so that it says anew where the workspace is", async () => {
    const changed = vi.fn(() => expect(sent).toHaveBeenCalledTimes(1));
    const now = vi.fn().mockResolvedValue({ word: "given", place: { ...spot, at: AT } });
    (window as AppWindow).heinzelDesktop = { clientFlavor: "native", place: { id: "from-the-app-0001", now, changed } };
    await tellWhere({ ask: true });
    expect(changed).toHaveBeenCalledTimes(1);
    await tellWhere();
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it("lets the app answer, and never asks the browser inside an app", async () => {
    const now = vi.fn().mockResolvedValue({ word: "given", place: { ...spot, at: AT }, guest: true });
    (window as AppWindow).heinzelDesktop = { clientFlavor: "native", place: { id: "from-the-app-0001", now } };
    expect(await tellWhere({ ask: true })).toBe("given");
    expect(now).toHaveBeenCalledWith(true);
    expect(bodies.at(-1)).toMatchObject({ guest: true });
    (window as AppWindow).heinzelDesktop = { clientFlavor: "native" }; // an app from before this
    expect(await tellWhere({ ask: true })).toBeNull();
    expect(measure).not.toHaveBeenCalled();
  });

  it("asks an hz that knows no places once only", async () => {
    answers(404);
    await tellWhere();
    await tellWhere();
    expect(sent).toHaveBeenCalledTimes(1);
  });

  it("holds a question up for two seconds at most, and not at all while the place is fresh", async () => {
    vi.useFakeTimers();
    measure.mockImplementation(() => undefined);
    let through = false;
    const waiting = freshPlace().then(() => {
      through = true;
    });
    await vi.advanceTimersByTimeAsync(WAITS_MS - 1);
    expect(through).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await waiting;
    startAgain();
    measure.mockImplementation((ok) => ok({ coords: spot, timestamp: Date.parse(AT) }));
    await tellWhere();
    sent.mockClear();
    await freshPlace();
    expect(sent).not.toHaveBeenCalled();
  });

  it("tells it again when the app has moved", async () => {
    const stop = followWhere();
    await vi.waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    window.dispatchEvent(new Event("heinzel-place-change"));
    await vi.waitFor(() => expect(sent).toHaveBeenCalledTimes(2));
    stop();
  });
});

describe("what an app or a browser said", () => {
  it("is taken apart, and nonsense is no answer", () => {
    for (const nonsense of [null, "given", {}, { word: "here" }, { word: "given" }, { word: "given", place: {} }])
      expect(whereOf(nonsense)).toBeNull();
    expect(whereOf({ word: "denied", place: spot })).toEqual({ word: "denied" });
  });
});
