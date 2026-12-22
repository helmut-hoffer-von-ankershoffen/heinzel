import { afterEach, describe, expect, it, vi } from "vitest";
import { deviceName, dropRefusedDevice, dropStaleDevice, forgetDevice, pairDevice } from "@/api/device";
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
