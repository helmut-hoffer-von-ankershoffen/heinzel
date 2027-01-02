import { act, render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { keys } from "@/api/keys";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { usePushRegistration } from "./usePushRegistration";

const REGISTRATION = {
  device: "1f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f",
  name: "iPhone",
  platform: "ios",
  environment: "production",
  topic: "team.example.app",
  token: "ab".repeat(32),
  public_key: "A".repeat(43),
};

/** What this hz lets a device's key do for its widgets; an app that doesn't know it leaves it out. */
const WIDGETS = ["widget.press"];

function Probe() {
  usePushRegistration();
  return null;
}

function mount(status: unknown, register = vi.fn<() => unknown>(() => ({ devices: [] }))) {
  const push = vi.fn(async (_request: { action: string }) => status);
  Object.assign(window, { heinzelDesktop: { push } });
  const { calls } = mockApi({ "/api/system/notify/push-register": register });
  const client = queryClient();
  const view = render(
    <Providers client={client}>
      <Probe />
    </Providers>,
  );
  return { ...view, client, push, calls };
}

const registers = (calls: Request[]) =>
  calls.filter((request) => new URL(request.url).pathname === "/api/system/notify/push-register");

afterEach(() => {
  delete (window as Window & { heinzelDesktop?: unknown }).heinzelDesktop;
  sessionStorage.clear();
  localStorage.clear();
});

describe("usePushRegistration", () => {
  it("registers this device again on every load while the workspace is on", async () => {
    const { push, calls } = mount(REGISTRATION);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    expect(push).toHaveBeenCalledWith({ action: "status" });
    expect(await registers(calls)[0]?.clone().json()).toEqual(REGISTRATION);
  });

  it("passes the app's action key and scopes on unchanged (ADR 0181)", async () => {
    const registration = { ...REGISTRATION, action_key: "B".repeat(43), action_scopes: ["notice.reply"] };
    const { calls } = mount(registration);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    expect(await registers(calls)[0]?.clone().json()).toEqual(registration);
  });

  it("registers an action key as the paired device, also in a tab with a session token", async () => {
    sessionStorage.setItem("hz.token", "session-token");
    localStorage.setItem("hz.device", "hzd_paired");
    const registration = { ...REGISTRATION, action_key: "B".repeat(43), action_scopes: ["attention"] };
    const { push, calls } = mount(registration);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    expect(push).toHaveBeenCalledWith({ action: "status", paired: true, widgets: WIDGETS });
    expect(registers(calls)[0]?.headers.get("authorization")).toBe("Bearer hzd_paired");
  });

  it("registers as the paired device also without an action key, so unpairing ends its pushes", async () => {
    sessionStorage.setItem("hz.token", "session-token");
    localStorage.setItem("hz.device", "hzd_paired");
    const { calls } = mount(REGISTRATION);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    expect(registers(calls)[0]?.headers.get("authorization")).toBe("Bearer hzd_paired");
  });

  it("registers again when the app says APNs gave a new token", async () => {
    const { calls } = mount(REGISTRATION);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    window.dispatchEvent(new Event("heinzel-push-refresh"));
    await waitFor(() => expect(registers(calls)).toHaveLength(2));
  });

  it("registers no push while push is off for this workspace", async () => {
    const { push, calls } = mount(null);
    await waitFor(() => expect(push).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(registers(calls)).toHaveLength(0);
  });

  it.each(["visibilitychange", "online", "hz:workspace-restored"])(
    "retries a transient failure on %s using the existing opt-in",
    async (event) => {
      const registered = { devices: [{ device: REGISTRATION.device }] };
      const register = vi
        .fn<() => unknown>(() => registered)
        .mockReturnValueOnce({ status: 503, body: { error: "Push relay unavailable" } });
      const { calls, client, push } = mount(REGISTRATION, register);
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
      const target = event === "visibilitychange" ? document : window;
      act(() => void target.dispatchEvent(new Event(event)));
      await waitFor(() => expect(client.getQueryData(keys.system.notify.push)).toEqual(registered));
      expect(registers(calls)).toHaveLength(2);
      expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "enable" }));
      act(() => void target.dispatchEvent(new Event(event)));
      await waitFor(() => expect(push.mock.calls.filter(([request]) => request.action === "status")).toHaveLength(3));
      expect(registers(calls)).toHaveLength(2);
    },
  );

  it("rechecks a registered phone after permission is revoked and restored", async () => {
    const registered = { devices: [{ device: REGISTRATION.device }] };
    const { client, calls, push } = mount(
      REGISTRATION,
      vi.fn(() => registered),
    );
    await waitFor(() => expect(client.getQueryData(keys.system.notify.push)).toEqual(registered));
    push.mockResolvedValue({ device: REGISTRATION.device, permissionNeeded: true });
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() =>
      expect(client.getQueryData(keys.system.notify.thisDevice)).toMatchObject({ permissionNeeded: true }),
    );
    expect(registers(calls)).toHaveLength(1);
    push.mockResolvedValue(REGISTRATION);
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(registers(calls)).toHaveLength(2));
    expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "enable" }));
  });

  it("keeps an opted-out device off on reconnect", async () => {
    const { push, calls } = mount(null);
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    act(() => void window.dispatchEvent(new Event("online")));
    await waitFor(() => expect(push).toHaveBeenCalledTimes(2));
    expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "enable" }));
    expect(registers(calls)).toHaveLength(0);
  });

  it("does not retry a device known to be removed", async () => {
    const { calls, client, push } = mount(REGISTRATION);
    client.setQueryData(keys.system.notify.push, { devices: [], removed: [{ device: REGISTRATION.device }] });
    await waitFor(() => expect(push).toHaveBeenCalledTimes(1));
    act(() => void window.dispatchEvent(new Event("online")));
    await waitFor(() => expect(push).toHaveBeenCalledTimes(2));
    expect(registers(calls)).toHaveLength(0);
  });

  it("cancels queued recovery on unmount", async () => {
    let complete!: (answer: unknown) => void;
    const waiting = new Promise((resolve) => {
      complete = resolve;
    });
    const register = vi.fn(() => waiting);
    const { calls, client, unmount } = mount(REGISTRATION, register);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    act(() => {
      window.dispatchEvent(new Event("online"));
      window.dispatchEvent(new Event("hz:workspace-restored"));
      document.dispatchEvent(new Event("visibilitychange"));
    });
    unmount();
    await act(async () => complete({ devices: [{ device: REGISTRATION.device }] }));
    expect(client.getQueryData(keys.system.notify.push)).toBeUndefined();
    expect(registers(calls)).toHaveLength(1);
  });

  describe("first registration", () => {
    const status = { feature: true, on: true, devices: [], removed: [] };
    const accepted = { ...status, devices: [{ device: REGISTRATION.device }] };
    function first(
      options: {
        live?: () => unknown;
        previous?: readonly string[];
        eligible?: boolean;
        token?: string | null;
        session?: string;
        ready?: () => unknown;
      } = {},
    ) {
      if (options.token !== null) localStorage.setItem("hz.device", options.token ?? "hzd_paired");
      sessionStorage.setItem("hz.token", options.session ?? "session");
      const push = vi.fn(async ({ action }: { action: string }) => {
        if (action === "candidate" && options.eligible !== false) return { previous: options.previous ?? [] };
        if (action === "automatic") return options.ready ? options.ready() : REGISTRATION;
        return null;
      });
      Object.assign(window, { heinzelDesktop: { push } });
      const { calls } = mockApi({
        "/api/system/notify/push": options.live ?? (() => status),
        "/api/system/notify/push-register": () => accepted,
      });
      const client = queryClient();
      render(
        <Providers client={client}>
          <Probe />
        </Providers>,
      );
      return { push, calls, client };
    }

    it("registers on first open with a live paired status, without asking for permission", async () => {
      const { calls, push, client } = first();
      await waitFor(() => expect(client.getQueryData(keys.system.notify.push)).toEqual(accepted));
      expect(calls.map((request) => new URL(request.url).pathname)).toEqual([
        "/api/system/notify/push",
        "/api/system/notify/push-register",
      ]);
      expect(calls.every((request) => request.headers.get("authorization") === "Bearer hzd_paired")).toBe(true);
      expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "enable" }));
      expect(await registers(calls)[0]?.clone().json()).toEqual(REGISTRATION);
    });

    it.each([
      ["workspace switch is off", { live: () => ({ ...status, on: false }) }],
      ["feature is off", { live: () => ({ ...status, feature: false }) }],
      ["removals are unknown", { live: () => ({ ...status, removed: null }) }],
      [
        "prior pairing was removed remotely",
        { previous: ["old"], live: () => ({ ...status, removed: [{ device: "old" }] }) },
      ],
      [
        "prior registration has not retired",
        { previous: ["old"], live: () => ({ ...status, devices: [{ device: "old" }] }) },
      ],
      ["workspace is ineligible or stopped", { eligible: false }],
    ] as const)("keeps push off when %s", async (_reason, options) => {
      const { push, calls } = first(options);
      await waitFor(() => expect(push).toHaveBeenCalledWith(expect.objectContaining({ action: "key" })));
      expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "automatic" }));
      expect(registers(calls)).toHaveLength(0);
    });

    it("uses the phone's paired iCloud sign-in for delivery without a local action key", async () => {
      const { calls, push } = first({ token: null, session: "hzd_cloud" });
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
      expect(calls.every((request) => request.headers.get("authorization") === "Bearer hzd_cloud")).toBe(true);
      expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "key" }));
      expect(await registers(calls)[0]?.clone().json()).not.toHaveProperty("action_key");
    });

    it("waits for pairing and retries on a confirmed workspace", async () => {
      const { push, calls } = first({ token: null });
      await waitFor(() => expect(push).toHaveBeenCalledWith({ action: "status" }));
      expect(calls).toHaveLength(0);
      localStorage.setItem("hz.device", "hzd_paired");
      act(() => void window.dispatchEvent(new Event("heinzel-push-refresh")));
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
    });

    it("retries when Apple permission or a token becomes available", async () => {
      const ready = vi.fn(() => REGISTRATION as unknown).mockReturnValueOnce(null);
      const { push, calls } = first({ ready });
      await waitFor(() => expect(push).toHaveBeenCalledWith(expect.objectContaining({ action: "key" })));
      expect(registers(calls)).toHaveLength(0);
      act(() => void window.dispatchEvent(new Event("online")));
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
    });

    it("drops the result when the pairing changes during enrollment", async () => {
      const { calls, push } = first({
        ready: () => {
          localStorage.removeItem("hz.device");
          return REGISTRATION;
        },
      });
      await waitFor(() => expect(push).toHaveBeenCalledWith(expect.objectContaining({ action: "automatic" })));
      expect(registers(calls)).toHaveLength(0);
    });
  });

  describe("without push, the action key alone (ADR 0181)", () => {
    const KEY = {
      device: REGISTRATION.device,
      name: "Mac",
      platform: "macos",
      action_key: "B".repeat(43),
      action_scopes: ["attention"],
    };
    const mountKey = (key: unknown) => {
      const push = vi.fn(async ({ action }: { action: string }) => (action === "key" ? key : null));
      Object.assign(window, { heinzelDesktop: { push } });
      const { calls } = mockApi({ "/api/system/notify/push-register": () => ({ devices: [] }) });
      render(
        <Providers client={queryClient()}>
          <Probe />
        </Providers>,
      );
      return { push, calls };
    };

    it("registers the key as the paired device, with no token or push field", async () => {
      localStorage.setItem("hz.device", "hzd_paired");
      const { push, calls } = mountKey(KEY);
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
      expect(push).toHaveBeenCalledWith({ action: "key", paired: true, widgets: WIDGETS });
      expect(registers(calls)[0]?.headers.get("authorization")).toBe("Bearer hzd_paired");
      expect(await registers(calls)[0]?.clone().json()).toEqual(KEY);
    });

    it("asks for no key from a page that is not paired", async () => {
      const { push, calls } = mountKey(KEY);
      await waitFor(() => expect(push).toHaveBeenCalled());
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "key" }));
      expect(registers(calls)).toHaveLength(0);
    });

    const HOME = { on: true, places: [{ id: "p-home", name: "Home" }] };
    const mountPlaces = (said: { may?: unknown; named: object; register?: (request: Request) => unknown }) => {
      localStorage.setItem("hz.device", "hzd_paired");
      const place = {
        id: "from-the-app-0001",
        changed: vi.fn(async () => true),
        ...("may" in said ? { may: vi.fn(async () => said.may) } : {}),
      };
      const push = vi.fn(async ({ action }: { action: string }) => (action === "key" ? KEY : null));
      Object.assign(window, { heinzelDesktop: { push, place } });
      const { calls } = mockApi({
        "/api/system/notify/push-register": said.register ?? (() => ({ devices: [] })),
        "/api/system/place/named": () => said.named,
      });
      const client = queryClient();
      render(
        <Providers client={client}>
          <Probe />
        </Providers>,
      );
      return { calls, client, place };
    };
    const bodies = (calls: Request[]) => Promise.all(registers(calls).map((request) => request.clone().json()));

    it("asks that the key may tell of places where the workspace is the person's own", async () => {
      const { calls, place } = mountPlaces({ may: "always", named: HOME });
      await waitFor(() => expect(place.changed).toHaveBeenCalledTimes(1));
      expect(await bodies(calls)).toEqual([{ ...KEY, places: true }]);
    });

    it("asks for no places in another person's workspace, until they say that it is theirs", async () => {
      const { calls, place } = mountPlaces({ may: null, named: HOME });
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
      expect(await bodies(calls)).toEqual([{ ...KEY, places: false }]);
      expect(place.changed).not.toHaveBeenCalled();
      place.may?.mockResolvedValue("open");
      window.dispatchEvent(new Event("hz:place-told"));
      await waitFor(() => expect(registers(calls)).toHaveLength(2));
      expect((await bodies(calls))[1]).toEqual({ ...KEY, places: true });
    });

    it("says nothing of places in an app that tells of none", async () => {
      const { calls } = mountPlaces({ named: HOME });
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
      expect(await bodies(calls)).toEqual([KEY]);
    });

    it("registers again with the first place, after the last one and when the switch changes", async () => {
      const { calls, client } = mountPlaces({ may: "always", named: { on: true, places: [] } });
      await waitFor(() => expect(client.getQueryData(keys.system.namedPlaces)).toBeDefined());
      await waitFor(() => expect(registers(calls)).toHaveLength(1));
      const now = [HOME, { on: false, places: HOME.places }, HOME, { on: true, places: [] }];
      for (const [at, view] of now.entries()) {
        client.setQueryData(keys.system.namedPlaces, view);
        await waitFor(() => expect(registers(calls)).toHaveLength(at + 2));
      }
    });

    it("keeps the countdown and the push at an hz that doesn't know the word yet", async () => {
      const register = async (request: Request) =>
        "places" in (await request.clone().json())
          ? { status: 422, body: { error: "Extra inputs are not permitted" } }
          : { devices: [] };
      const { calls } = mountPlaces({ may: "always", named: HOME, register });
      await waitFor(() => expect(registers(calls)).toHaveLength(2));
      expect(await bodies(calls)).toEqual([{ ...KEY, places: true }, KEY]);
    });

    it("registers nothing when the app has no key to give", async () => {
      localStorage.setItem("hz.device", "hzd_paired");
      const { push, calls } = mountKey(null);
      await waitFor(() => expect(push).toHaveBeenCalledWith({ action: "key", paired: true, widgets: WIDGETS }));
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(registers(calls)).toHaveLength(0);
    });
  });
});
