import { afterEach, describe, expect, it, vi } from "vitest";
import {
  deviceName,
  dropRefusedDevice,
  dropStaleDevice,
  followSessions,
  forgetDevice,
  LINK_AGAIN_MS,
  linkToken,
  pairDevice,
} from "@/api/device";
import { DEVICE_KEY, deviceToken, token } from "@/api/token";
import { captureInstallPrompt, install, installState } from "./install";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("pairing", () => {
  it("asks for a device token once, with the session token, and keeps it", async () => {
    sessionStorage.setItem("hz.token", "session");
    const requests: Request[] = [];
    const fetcher = vi.fn(async (request: Request) => {
      requests.push(request);
      return Response.json({ id: "ab12", name: "Chrome on macOS", token: "hzd_device" });
    });
    expect(await pairDevice(fetcher as unknown as typeof fetch)).toBe(true);
    expect(deviceToken()).toBe("hzd_device");
    expect(requests[0]?.headers.get("Authorization")).toBe("Bearer session");
    expect(new URL(requests[0]?.url ?? "").pathname).toBe("/api/_web/device");
    expect(await pairDevice(fetcher as unknown as typeof fetch)).toBe(true);
    expect(fetcher).toHaveBeenCalledTimes(1); // paired already
    expect(token()).toBe("session"); // the session token comes first
    sessionStorage.clear();
    expect(token()).toBe("hzd_device"); // reopened from the Dock
  });

  it("says which device it is already, for a new link in a browser that is paired", async () => {
    sessionStorage.setItem("hz.token", "session-a");
    const requests: Request[] = [];
    const fetcher = vi.fn(async (request: Request) => {
      requests.push(request);
      return Response.json(request.method === "POST" ? { token: "hzd_device" } : { id: "ab12" });
    });
    await pairDevice(fetcher as unknown as typeof fetch);
    sessionStorage.setItem("hz.token", "session-b");
    await dropStaleDevice(fetcher as unknown as typeof fetch);
    const telling = requests.filter((request) => request.method === "PUT");
    expect(telling).toHaveLength(1);
    expect(telling[0]?.headers.get("Authorization")).toBe("Bearer session-b");
    expect(await telling[0]?.json()).toEqual({ token: "hzd_device" });
  });

  it("tells it again when a native app replaces the session in place", async () => {
    localStorage.setItem(DEVICE_KEY, "hzd_device");
    sessionStorage.setItem("hz.token", "session-c");
    const told: (string | null)[] = [];
    const stop = followSessions((async (request: Request) => {
      told.push(request.headers.get("Authorization"));
      return Response.json({ id: "ab12" });
    }) as unknown as typeof fetch);
    sessionStorage.setItem("hz.token", "session-d");
    window.dispatchEvent(new Event("storage"));
    await vi.waitFor(() => expect(told).toEqual(["Bearer session-d"]));
    window.dispatchEvent(new Event("focus"));
    await Promise.resolve();
    expect(told).toHaveLength(1); // once per session
    stop();
  });

  it("forgets nothing while the host can't read its list of devices", async () => {
    const words = "Heinzel can't read its list of paired devices right now.";
    const busy = vi.fn(async () => Response.json({ error: words }, { status: 503 }));
    const fetcher = busy as unknown as typeof fetch;
    localStorage.setItem(DEVICE_KEY, "hzd_mine");
    await expect(forgetDevice(fetcher)).rejects.toThrow(words);
    await dropRefusedDevice(503, "hzd_mine", fetcher);
    await dropRefusedDevice(401, "hzd_mine", fetcher); // an answer that was on its way; the check says it can't tell
    sessionStorage.setItem("hz.token", "session");
    await dropStaleDevice(fetcher);
    await dropRefusedDevice(401, "session", fetcher);
    expect(localStorage.getItem(DEVICE_KEY)).toBe("hzd_mine");
    expect(sessionStorage.getItem("hz.token")).toBe("session");
  });

  it("signs this page out when it is unpaired", async () => {
    localStorage.setItem(DEVICE_KEY, "hzd_mine");
    sessionStorage.setItem("hz.token", "session");
    await forgetDevice((async () => Response.json({ revoked: ["ab12"] })) as unknown as typeof fetch);
    expect(token()).toBeNull();
  });

  it.each([
    ["says it couldn't", async () => Response.json({ error: "Nothing was removed." }, { status: 503 }), "Nothing was"],
    ["fails", async () => new Response("Internal Server Error", { status: 500 }), ""],
    ["can't be reached", async () => Promise.reject(new TypeError("offline")), "offline"],
  ])("keeps the token to ask again when the host %s", async (_, fetcher, words) => {
    localStorage.setItem(DEVICE_KEY, "hzd_mine");
    sessionStorage.setItem("hz.token", "session");
    await expect(forgetDevice(fetcher as unknown as typeof fetch)).rejects.toThrow(words);
    expect(localStorage.getItem(DEVICE_KEY)).toBe("hzd_mine");
    expect(token()).toBe("session");
  });

  it("hands on a link's own token, made again halfway through its hour, or this page's when the host can't make one", async () => {
    sessionStorage.setItem("hz.token", "old-host");
    expect(await linkToken((async () => new Response(null, { status: 404 })) as unknown as typeof fetch)).toBe(
      "old-host",
    );
    sessionStorage.setItem("hz.token", "new-host");
    vi.useFakeTimers();
    try {
      const made = vi.fn(async () => Response.json({ token: `of-its-own-${made.mock.calls.length}` }));
      const ask = () => linkToken(made as unknown as typeof fetch);
      expect(await ask()).toBe("of-its-own-1");
      expect(await ask()).toBe("of-its-own-1");
      vi.advanceTimersByTime(LINK_AGAIN_MS); // before the hour is over that a link nobody opened has
      expect(await ask()).toBe("of-its-own-2");
      vi.advanceTimersByTime(LINK_AGAIN_MS);
      const full = async () => Response.json({ error: "no room for one more" }, { status: 409 });
      await expect(linkToken(full as unknown as typeof fetch)).rejects.toThrow("no room for one more");
      localStorage.setItem(DEVICE_KEY, "hzd_mine");
      const gone = async () => {
        sessionStorage.removeItem("hz.token"); // the link ended while the page asked
        throw new TypeError("not reachable");
      };
      expect(await linkToken(gone as unknown as typeof fetch)).not.toBe("hzd_mine");
      expect(await linkToken(made as unknown as typeof fetch)).toBe(""); // a browser's own key makes no link
    } finally {
      vi.useRealTimers();
    }
  });

  it("doesn't pair without a session token, or when the server refuses", async () => {
    const fetcher = vi.fn(async () => Response.json({ error: "no" }, { status: 403 }));
    expect(await pairDevice(fetcher as unknown as typeof fetch)).toBe(false);
    expect(fetcher).not.toHaveBeenCalled();
    sessionStorage.setItem("hz.token", "session");
    expect(await pairDevice(fetcher as unknown as typeof fetch)).toBe(false);
    expect(deviceToken()).toBeNull();
  });

  it("drops a device token the server refused, and forgets it on request", async () => {
    localStorage.setItem(DEVICE_KEY, "hzd_old");
    await dropRefusedDevice(200, "hzd_old");
    expect(deviceToken()).toBe("hzd_old");
    await dropRefusedDevice(401, "hzd_old", async () => new Response(null, { status: 401 }));
    expect(deviceToken()).toBeNull();
    localStorage.setItem(DEVICE_KEY, "hzd_mine");
    const fetcher = vi.fn(async () => Response.json({ revoked: ["ab12"] }));
    await forgetDevice(fetcher as unknown as typeof fetch);
    expect(deviceToken()).toBeNull();
  });

  it("pairs again with a fresh sign-in link when the host refuses the kept device token (jg2t5)", async () => {
    localStorage.setItem(DEVICE_KEY, "hzd_removed");
    sessionStorage.setItem("hz.token", "fresh");
    const fetcher = vi.fn(async (request: Request) =>
      request.method === "POST" ? Response.json({ token: "hzd_new" }) : new Response(null, { status: 401 }),
    );
    await dropStaleDevice(fetcher as unknown as typeof fetch);
    expect(fetcher.mock.calls[0]?.[0].headers.get("Authorization")).toBe("Bearer hzd_removed");
    expect(await pairDevice(fetcher as unknown as typeof fetch)).toBe(true);
    expect(deviceToken()).toBe("hzd_new");
  });

  it("keeps a pairing the host takes or cannot answer for, and asks nothing without a link", async () => {
    localStorage.setItem(DEVICE_KEY, "hzd_mine");
    const taken = vi.fn(async () => new Response(null, { status: 200 }));
    await dropStaleDevice(taken as unknown as typeof fetch);
    expect(taken).not.toHaveBeenCalled(); // no session token: nothing to pair with
    sessionStorage.setItem("hz.token", "fresh");
    await dropStaleDevice(taken as unknown as typeof fetch);
    await dropStaleDevice(async () => Promise.reject(new TypeError("offline")));
    expect(deviceToken()).toBe("hzd_mine");
  });

  it.each([
    ["on another device", "https://mini.example.ts.net/", undefined, null],
    ["on this computer", "http://127.0.0.1:8737/", undefined, "session"],
    ["in a native app", "https://mini.example.ts.net/", { mobileWorkspace: true }, "session"],
  ])("lets go of the link's token once paired only in a browser elsewhere: %s", async (_where, url, native, kept) => {
    vi.stubGlobal("location", new URL(url));
    vi.stubGlobal("heinzelDesktop", native);
    sessionStorage.setItem("hz.token", "session");
    const paired = vi.fn(async () => Response.json({ token: "hzd_device" }));
    expect(await pairDevice(paired as unknown as typeof fetch)).toBe(true);
    expect(sessionStorage.getItem("hz.token")).toBe(kept);
    expect(token()).toBe(kept ?? "hzd_device");
    sessionStorage.setItem("hz.token", "another link");
    await dropStaleDevice(async () => Promise.reject(new TypeError("offline")));
    expect(sessionStorage.getItem("hz.token")).toBe("another link"); // not confirmed: both stay
    await dropStaleDevice(async () => new Response(null, { status: 200 }));
    expect(sessionStorage.getItem("hz.token")).toBe(kept && "another link");
    vi.unstubAllGlobals();
  });

  it("names the device by browser and system only", () => {
    const mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)";
    expect(deviceName(`${mac} Chrome/141.0 Safari/537.36`)).toBe("Chrome on macOS");
    expect(deviceName(`${mac} Version/19.0 Safari/605.1.15`)).toBe("Safari on macOS");
    expect(deviceName("Mozilla/5.0 (X11; Linux x86_64) Gecko/20100101 Firefox/145.0")).toBe("Firefox on Linux");
  });

  it("never calls an iPhone or an iPad a Mac", () => {
    const phone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko)";
    const desk = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)";
    const app = (clientOS: string) => ({ clientFlavor: "native", clientOS });
    expect(deviceName(phone, 5, app("iOS"))).toBe("Heinzel app on iPhone");
    expect(deviceName(desk, 5, app("iPadOS"))).toBe("Heinzel app on iPad");
    expect(deviceName(desk, 0, app("macOS"))).toBe("Heinzel app on macOS");
    expect(deviceName(`${phone} Version/27.2 Mobile/15E148 Safari/604.1`, 5)).toBe("Safari on iPhone");
    expect(deviceName(`${phone} CriOS/141.0 Mobile/15E148 Safari/604.1`, 5)).toBe("Chrome on iPhone");
    expect(deviceName(`${desk} Version/27.2 Safari/605.1.15`, 5)).toBe("Safari on iPad");
    expect(deviceName("Mozilla/5.0 (Linux; Android 16) Chrome/141.0 Mobile Safari/537.36", 5)).toBe(
      "Chrome on Android",
    );
  });
});

describe("installing", () => {
  it("recognizes iPad desktop mode and its installed Home Screen app", () => {
    const ipad = {
      userAgent: "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Safari/605.1.15",
      platform: "MacIntel",
      maxTouchPoints: 5,
    };
    vi.stubGlobal("navigator", ipad);
    expect(installState()).toBe("ios");
    vi.stubGlobal("navigator", { ...ipad, standalone: true });
    expect(installState()).toBe("installed");
  });

  it("counts the native app's page as installed, so the iPad app shows no Add to Home Screen hint", () => {
    vi.stubGlobal("navigator", {
      userAgent: "Mozilla/5.0 (iPad; CPU OS 27_2 like Mac OS X) AppleWebKit/605.1.15",
      platform: "iPad",
      maxTouchPoints: 5,
    });
    expect(installState()).toBe("ios");
    const host = window as Window & { heinzelDesktop?: unknown };
    host.heinzelDesktop = { appBuild: "1" };
    try {
      expect(installState()).toBe("installed");
    } finally {
      delete host.heinzelDesktop;
    }
  });

  it("keeps the browser's prompt and shows it when asked", async () => {
    const target = new EventTarget() as unknown as Window;
    captureInstallPrompt(target);
    const prompt = vi.fn(async () => {});
    const event = Object.assign(new Event("beforeinstallprompt", { cancelable: true }), {
      prompt,
      userChoice: Promise.resolve({ outcome: "accepted" }),
    });
    target.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);
    expect(installState()).toBe("prompt");
    expect(await install()).toBe(true);
    expect(prompt).toHaveBeenCalled();
    expect(installState()).not.toBe("prompt");
  });

  it("tells Safari's menu item", () => {
    vi.spyOn(navigator, "userAgent", "get").mockReturnValue(
      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/19.0 Safari/605.1.15",
    );
    expect(installState()).toBe("safari");
  });
});
