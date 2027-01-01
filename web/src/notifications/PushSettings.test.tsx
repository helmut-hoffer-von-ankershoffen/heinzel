import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchemaPushStatus } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { PushSettings, registerPush } from "./PushSettings";
import { usePushRegistration } from "./usePushRegistration";

const KINDS = { draft: true, heinzel: true, failed: true, doctor: true, release: true, plugin: true, calendar: true };
const base: SchemaPushStatus = {
  feature: true,
  on: true,
  kinds: KINDS,
  devices: [],
  detail: "No device is registered.",
  share: false,
};
const PHONE = {
  device: "0f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f",
  name: "iPhone",
  platform: "ios" as const,
  registered: "2026-11-28T12:00:00Z",
  linked: true,
};

function RegistrationProbe() {
  usePushRegistration();
  return null;
}

function show(
  initial: Partial<SchemaPushStatus> = {},
  options: { register?: () => unknown; unregister?: () => unknown; watch?: boolean } = {},
) {
  let status: SchemaPushStatus = { ...base, ...initial };
  const { calls } = mockApi({
    "/api/system/notify/push": () => status,
    "/api/system/notify/push-register": () => {
      const result = options.register?.();
      if (result !== undefined) return result;
      status = { ...status, devices: [PHONE] };
      return status;
    },
    "/api/system/notify/push-allow": () => {
      status = { ...status, removed: [] };
      return status;
    },
    "/api/system/notify/push-unregister": () => {
      const result = options.unregister?.();
      if (result !== undefined) return result;
      status = { ...status, devices: [] };
      return status;
    },
    "/api/system/config/set": (request: Request) => {
      const query = new URL(request.url).searchParams;
      const key = (query.get("key") ?? "").replace("system.notify.", "");
      const on = query.get("value") === "true";
      status =
        key === "push" ? { ...status, on } : { ...status, kinds: { ...status.kinds, [key.replace("push_", "")]: on } };
      return { key: query.get("key"), value: query.get("value"), scope: "user" };
    },
  });
  const view = render(
    <Providers client={queryClient()}>
      {options.watch && <RegistrationProbe />}
      <PushSettings />
    </Providers>,
  );
  return { ...view, calls, user: userEvent.setup() };
}

const REGISTRATION = {
  device: "1f8c4f5e-1d2b-4c3a-9e8f-7a6b5c4d3e2f",
  name: "iPhone",
  platform: "ios",
  environment: "production",
  topic: "team.example.app",
  token: "ab".repeat(32),
  public_key: "A".repeat(43),
};

const call = (calls: Request[], path: string) => calls.find((request) => new URL(request.url).pathname === path);

afterEach(() => {
  delete (window as Window & { heinzelDesktop?: unknown }).heinzelDesktop;
  localStorage.clear();
  sessionStorage.clear();
});

describe("PushSettings", () => {
  it("shows nothing while the feature is dark", async () => {
    const { container, calls } = show({ feature: false });
    await waitFor(() => expect(call(calls, "/api/system/notify/push")).toBeDefined());
    expect(container).toBeEmptyDOMElement();
  });

  it("offers the switch and one switch per kind, all on by default", async () => {
    const { container } = show();
    expect(await screen.findByRole("switch", { name: "Push to your devices" })).toHaveAttribute("aria-checked", "true");
    for (const name of ["Drafts to approve", "Heinzel notifications", "Calendar reminders"])
      expect(screen.getByRole("switch", { name })).toHaveAttribute("aria-checked", "true");
    await expectAccessible(container);
  });

  it("switches one kind off in the user configuration", async () => {
    const { calls, user } = show();
    await user.click(await screen.findByRole("switch", { name: "Failed runs" }));
    await waitFor(() =>
      expect(screen.getByRole("switch", { name: "Failed runs" })).toHaveAttribute("aria-checked", "false"),
    );
    const set = call(calls, "/api/system/config/set");
    expect(set && Object.fromEntries(new URL(set.url).searchParams)).toEqual({
      key: "system.notify.push_failed",
      value: "false",
      scope: "user",
    });
  });

  it("hides the kinds while push is off", async () => {
    show({ on: false });
    expect(await screen.findByRole("switch", { name: "Push to your devices" })).toHaveAttribute(
      "aria-checked",
      "false",
    );
    expect(screen.queryByRole("switch", { name: "Failed runs" })).toBeNull();
    expect(screen.getByText(/Nothing is sent to the push relay/)).toBeInTheDocument();
    expect(screen.queryByText(/opening your own workspace registers this device/)).toBeNull();
  });

  it("says what a connected phone must do to be listed", async () => {
    show();
    expect(await screen.findByText("No device gets pushes yet.")).toBeInTheDocument();
    expect(screen.getByText(/opening your own workspace registers this device/)).toBeInTheDocument();
    expect(screen.getByText("Devices").compareDocumentPosition(screen.getByText("Heinzel notifications"))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    );
  });

  it("lists the devices without tokens and forgets one", async () => {
    const { calls, user } = show({ devices: [PHONE] });
    expect(await screen.findByText("iPhone")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Stop pushing to iPhone" }));
    await waitFor(() => expect(screen.queryByText("iPhone")).toBeNull());
    const forgot = call(calls, "/api/system/notify/push-unregister");
    expect(forgot && new URL(forgot.url).searchParams.get("device")).toBe(PHONE.device);
    expect(forgot && new URL(forgot.url).searchParams.get("own")).toBeNull();
  });

  it("lists a removed device and allows it again", async () => {
    const { calls, user, container } = show({
      removed: [{ device: PHONE.device, name: "Old iPad", platform: "ios" }],
    });
    expect(await screen.findByText("Removed devices")).toBeInTheDocument();
    await expectAccessible(container);
    await user.click(screen.getByRole("button", { name: "Allow Old iPad again" }));
    await waitFor(() => expect(screen.queryByText("Removed devices")).toBeNull());
    const allowed = call(calls, "/api/system/notify/push-allow");
    expect(allowed && new URL(allowed.url).searchParams.get("device")).toBe(PHONE.device);
  });

  it("in a browser, says to use the app", async () => {
    show();
    expect(await screen.findByText(/Turn on push in the Heinzel app/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Push to this device" })).toBeNull();
  });

  it("in the app, registers this device with what the app gives", async () => {
    const registration = {
      device: PHONE.device,
      name: "iPhone",
      platform: "ios",
      environment: "production",
      topic: "team.example.app",
      token: "ab".repeat(32),
      public_key: "A".repeat(43),
    };
    const push = vi.fn(async ({ action }: { action: string }) => (action === "status" ? null : registration));
    Object.assign(window, { heinzelDesktop: { push } });
    const { calls, user } = show();
    await user.click(await screen.findByRole("button", { name: "Push to this device" }));
    await waitFor(() => expect(call(calls, "/api/system/notify/push-register")).toBeDefined());
    expect(push).toHaveBeenCalledWith({ action: "enable" });
    const sent = call(calls, "/api/system/notify/push-register");
    // The token and key travel in the JSON body, never in the URL.
    expect(sent && new URL(sent.url).search).toBe("");
    expect(sent && (await sent.clone().json())).toEqual(registration);
    expect(await screen.findByText("iPhone")).toBeInTheDocument();
  });

  it("offers manual setup for a direct remote pairing without iCloud or a location choice", async () => {
    localStorage.setItem("hz.device", "hzd_direct");
    const push = vi.fn(async ({ action }: { action: string }) => (action === "enable" ? REGISTRATION : null));
    Object.assign(window, { heinzelDesktop: { push } });
    const { user, calls } = show({}, { watch: true });
    await waitFor(() => expect(push).toHaveBeenCalledWith({ action: "candidate", paired: true }));
    expect(await screen.findByText(/If you paired directly with a Mac/)).toBeInTheDocument();
    expect(call(calls, "/api/system/notify/push-register")).toBeUndefined();
    await user.click(screen.getByRole("button", { name: "Push to this device" }));
    await waitFor(() => expect(call(calls, "/api/system/notify/push-register")).toBeDefined());
    expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "automatic" }));
  });

  it("offers retry when only the app has push on for this device", async () => {
    const registration = { ...REGISTRATION, device: PHONE.device };
    const push = vi.fn(async () => registration);
    Object.assign(window, { heinzelDesktop: { push } });
    const { user, calls } = show({ devices: [{ ...PHONE, device: REGISTRATION.device }] });
    const retry = await screen.findByRole("button", { name: "Retry push setup" });
    expect(screen.queryByRole("button", { name: "Stop pushing to this device" })).toBeNull();
    expect(screen.getByText("Push setup is unfinished on this device.")).toBeInTheDocument();
    await user.click(retry);
    expect(await screen.findByRole("button", { name: "Stop pushing to this device" })).toBeInTheDocument();
    expect(call(calls, "/api/system/notify/push-register")).toBeDefined();
    expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "enable" }));
  });

  it("shows revoked permission and recovers when the phone allows notifications again", async () => {
    let allowed = false;
    const push = vi.fn(async () =>
      allowed ? { ...REGISTRATION, device: PHONE.device } : { device: PHONE.device, permissionNeeded: true },
    );
    Object.assign(window, { heinzelDesktop: { push } });
    const { calls } = show({ devices: [PHONE] }, { watch: true });
    const guidance = await screen.findByText(/Allow notifications for Heinzel in this device/);
    expect(screen.getByRole("button", { name: "Stop pushing to this device" })).toBeEnabled();
    expect(call(calls, "/api/system/notify/push-register")).toBeUndefined();
    allowed = true;
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(call(calls, "/api/system/notify/push-register")).toBeDefined());
    expect(guidance).not.toBeInTheDocument();
    expect(push).not.toHaveBeenCalledWith(expect.objectContaining({ action: "enable" }));
  });

  it("waits for the local stop when the phone cannot read its identity, even after a refresh", async () => {
    let identity: "ready" | "locked" | "off" = "ready";
    const push = vi.fn(async ({ action, device }: { action: string; device?: string }) => {
      if (action === "disable" && device === PHONE.device && identity === "ready") {
        identity = "off";
        return { device };
      }
      return identity === "ready" ? { ...REGISTRATION, device: PHONE.device } : null;
    });
    Object.assign(window, { heinzelDesktop: { push } });
    const first = show({ devices: [PHONE] });
    const stop = await screen.findByRole("button", { name: "Stop pushing to this device" });
    identity = "locked";
    await first.user.click(stop);
    expect(await screen.findByRole("alert")).toHaveTextContent("This device hasn’t confirmed");
    expect(push).toHaveBeenCalledWith({ action: "retire", device: PHONE.device });
    expect(call(first.calls, "/api/system/notify/push-unregister")).toBeUndefined();
    first.unmount();
    identity = "ready";
    const second = show({ devices: [PHONE] }, { watch: true });
    const retry = await screen.findByRole("button", { name: "Retry removal" });
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await second.user.click(retry);
    await screen.findByRole("button", { name: "Push to this device" });
    expect(identity).toBe("off");
    expect(call(second.calls, "/api/system/notify/push-unregister")).toBeDefined();
    expect(call(second.calls, "/api/system/notify/push-register")).toBeUndefined();
  });

  it("retries a failed removal after reload with the original device and own flag", async () => {
    let enabled = true;
    const push = vi.fn(async ({ action }: { action: string }) => {
      if (action === "disable") {
        enabled = false;
        return { device: PHONE.device };
      }
      return enabled ? { ...REGISTRATION, device: PHONE.device } : null;
    });
    Object.assign(window, { heinzelDesktop: { push } });
    const first = show({ devices: [PHONE] }, { unregister: () => ({ status: 503, body: {} }) });
    await first.user.click(await screen.findByRole("button", { name: "Stop pushing to this device" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The workspace hasn’t confirmed removal.");
    first.unmount();
    const second = show({ devices: [PHONE] }, { watch: true });
    const retry = await screen.findByRole("button", { name: "Retry removal" });
    expect(screen.queryByRole("button", { name: "Push to this device" })).toBeNull();
    await second.user.click(retry);
    await screen.findByRole("button", { name: "Push to this device" });
    expect(screen.queryByText("iPhone")).toBeNull();
    for (const { calls } of [first, second]) {
      const forgot = call(calls, "/api/system/notify/push-unregister");
      expect(forgot && Object.fromEntries(new URL(forgot.url).searchParams)).toEqual({
        device: PHONE.device,
        own: "true",
      });
      expect(call(calls, "/api/system/notify/push-register")).toBeUndefined();
    }
    expect(push.mock.calls.filter(([{ action }]) => action === "disable")).toHaveLength(1);
  });

  it("can retry a failed setup without asking for permission again", async () => {
    const registration = { ...REGISTRATION, device: PHONE.device };
    let local: typeof registration | null = null;
    const push = vi.fn(async ({ action }: { action: string }) => {
      if (action === "enable") local = registration;
      return local;
    });
    Object.assign(window, { heinzelDesktop: { push } });
    const refusal = vi.fn<() => unknown>().mockReturnValueOnce({ status: 503, body: {} });
    const { user } = show({}, { register: refusal });
    await user.click(await screen.findByRole("button", { name: "Push to this device" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't set up push. Try again.");
    const retry = await screen.findByRole("button", { name: "Retry push setup" });
    await waitFor(() => expect(retry).toBeEnabled());
    expect(screen.getByText("Push setup is unfinished on this device.")).toBeInTheDocument();
    expect(screen.queryByText(/opening your own workspace registers this device/)).toBeNull();
    await user.click(retry);
    expect(await screen.findByRole("button", { name: "Stop pushing to this device" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(push.mock.calls.filter(([{ action }]) => action === "enable")).toHaveLength(1);
  });

  it("can cancel unfinished setup and turn off push in the app", async () => {
    let local = true;
    const push = vi.fn(async ({ action }: { action: string }) => {
      if (action === "disable") {
        local = false;
        return { device: PHONE.device };
      }
      return local ? { ...REGISTRATION, device: PHONE.device } : null;
    });
    Object.assign(window, { heinzelDesktop: { push } });
    const { user, calls } = show();
    await user.click(await screen.findByRole("button", { name: "Cancel push setup" }));
    expect(await screen.findByRole("button", { name: "Push to this device" })).toBeInTheDocument();
    expect(call(calls, "/api/system/notify/push-register")).toBeUndefined();
    const forgot = call(calls, "/api/system/notify/push-unregister");
    expect(forgot && new URL(forgot.url).searchParams.get("own")).toBe("true");
  });

  it("a pending background registration cannot undo canceling setup", async () => {
    let local = true;
    const push = vi.fn(async ({ action }: { action: string }) => {
      if (action === "disable") {
        local = false;
        return { device: PHONE.device };
      }
      return local ? { ...REGISTRATION, device: PHONE.device } : null;
    });
    Object.assign(window, { heinzelDesktop: { push } });
    let complete!: (answer: SchemaPushStatus) => void;
    const pending = new Promise<SchemaPushStatus>((resolve) => {
      complete = resolve;
    });
    const register = vi.fn(() => pending);
    const { user, calls } = show({}, { register, watch: true });
    await waitFor(() => expect(register).toHaveBeenCalledTimes(1));
    await user.click(await screen.findByRole("button", { name: "Cancel push setup" }));
    expect(push).not.toHaveBeenCalledWith({ action: "disable", device: PHONE.device });
    complete({ ...base, devices: [PHONE] });
    expect(await screen.findByRole("button", { name: "Push to this device" })).toBeInTheDocument();
    expect(push).toHaveBeenCalledWith({ action: "disable", device: PHONE.device });
    expect(call(calls, "/api/system/notify/push-unregister")).toBeDefined();
    expect(register).toHaveBeenCalledTimes(1);
  });

  it("a removed device needs to be allowed before it can retry", async () => {
    const push = vi.fn(async () => ({ ...REGISTRATION, device: PHONE.device }));
    Object.assign(window, { heinzelDesktop: { push } });
    const { user, calls } = show({ removed: [PHONE] });
    const allow = await screen.findByRole("button", { name: "Allow iPhone again" });
    expect(screen.queryByRole("button", { name: "Retry push setup" })).toBeNull();
    await user.click(allow);
    expect(await screen.findByRole("button", { name: "Retry push setup" })).toBeInTheDocument();
    expect(call(calls, "/api/system/notify/push-register")).toBeUndefined();
  });

  it("asks a paired app for a key that may also press its widgets", async () => {
    localStorage.setItem("hz.device", "hzd_paired");
    const push = vi.fn(async () => null);
    Object.assign(window, { heinzelDesktop: { push } });
    const { user } = show();
    await user.click(await screen.findByRole("button", { name: "Push to this device" }));
    await waitFor(() =>
      expect(push).toHaveBeenCalledWith({ action: "enable", paired: true, widgets: ["widget.press"] }),
    );
  });

  it("in the app, turning this device off forgets its key and unregisters it at hz", async () => {
    const push = vi.fn(async ({ action }: { action: string }) =>
      action === "status"
        ? { ...REGISTRATION, device: PHONE.device }
        : action === "disable"
          ? { device: PHONE.device }
          : null,
    );
    Object.assign(window, { heinzelDesktop: { push } });
    const { calls, user } = show({ devices: [PHONE] });
    await user.click(await screen.findByRole("button", { name: "Stop pushing to this device" }));
    await waitFor(() => expect(call(calls, "/api/system/notify/push-unregister")).toBeDefined());
    expect(push).toHaveBeenCalledWith({ action: "disable", device: PHONE.device });
    const forgot = call(calls, "/api/system/notify/push-unregister");
    expect(forgot && new URL(forgot.url).searchParams.get("device")).toBe(PHONE.device);
    expect(forgot && new URL(forgot.url).searchParams.get("own")).toBe("true");
  });

  it("in the app, removing this device's own row also forgets its key", async () => {
    const push = vi.fn(async ({ action }: { action: string }) =>
      action === "status" ? { ...REGISTRATION, device: PHONE.device } : { device: PHONE.device },
    );
    Object.assign(window, { heinzelDesktop: { push } });
    const { user } = show({ devices: [PHONE] });
    await user.click(await screen.findByRole("button", { name: "Stop pushing to iPhone" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith({ action: "disable", device: PHONE.device }));
  });

  it("in the app, says why this device can't register", async () => {
    Object.assign(window, {
      heinzelDesktop: {
        push: vi.fn(async ({ action }: { action: string }) =>
          action === "status" ? null : { problem: "Notifications are off." },
        ),
      },
    });
    const { calls, user } = show();
    await user.click(await screen.findByRole("button", { name: "Push to this device" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Notifications are off.");
    expect(call(calls, "/api/system/notify/push-register")).toBeUndefined();
  });

  const KEYED = {
    ...REGISTRATION,
    device: PHONE.device,
    action_key: "B".repeat(43),
    action_scopes: ["attention", "notice.reply", "notice.decide"],
  };
  const ANSWER = "Answer from notifications on this device";
  const sentScopes = async (calls: Request[]) => {
    const sent = calls.filter((request) => new URL(request.url).pathname === "/api/system/notify/push-register");
    return Promise.all(sent.map(async (request) => (await request.clone().json()).action_scopes));
  };

  it("switches answering from notifications off and on for this device, keeping the countdown's scope", async () => {
    localStorage.setItem("hz.device", "hzd_paired");
    Object.assign(window, { heinzelDesktop: { push: vi.fn(async () => KEYED) } });
    const { calls, user, container } = show({ devices: [{ ...PHONE, actions: ["attention", "notice.reply"] }] });
    const toggle = await screen.findByRole("switch", { name: ANSWER });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("Can answer from notifications")).toBeInTheDocument();
    expect(screen.getByText(/Drafts to approve open Heinzel for review/)).toBeInTheDocument();
    await expectAccessible(container);
    await user.click(toggle);
    await waitFor(async () => expect(await sentScopes(calls)).toEqual([["attention"]]));
    expect(toggle).toHaveAttribute("aria-checked", "false");
    const sent = call(calls, "/api/system/notify/push-register");
    expect(sent?.headers.get("Authorization")).toBe("Bearer hzd_paired");
    await waitFor(() => expect(toggle).toBeEnabled());
    await user.click(toggle);
    await waitFor(async () => expect(await sentScopes(calls)).toEqual([["attention"], KEYED.action_scopes]));
  });

  it("sends no action key when answering is off and no other scope is left", async () => {
    localStorage.setItem("hz.device", "hzd_paired");
    const only = { ...KEYED, action_scopes: ["notice.reply"] };
    Object.assign(window, { heinzelDesktop: { push: vi.fn(async () => only) } });
    const { calls, user } = show();
    await user.click(await screen.findByRole("switch", { name: ANSWER }));
    await waitFor(() => expect(call(calls, "/api/system/notify/push-register")).toBeDefined());
    const sent = call(calls, "/api/system/notify/push-register");
    const body = sent && (await sent.clone().json());
    expect(body).not.toHaveProperty("action_key");
    expect(body).not.toHaveProperty("action_scopes");
    expect(sent?.headers.get("Authorization")).toBe("Bearer hzd_paired");
  });

  it("says which device isn't linked to a paired one, so unpairing wouldn't end its notices", async () => {
    const { container } = show({ devices: [{ ...PHONE, linked: false }] });
    expect(await screen.findByText(/Not linked to a paired device yet/)).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("says nothing about a device that is linked", async () => {
    show({ devices: [{ ...PHONE, linked: true }] });
    await screen.findByRole("button", { name: /iPhone/ });
    expect(screen.queryByText(/Not linked to a paired device yet/)).toBeNull();
  });

  it("registers with the paired device's token also without an action key", async () => {
    localStorage.setItem("hz.device", "hzd_paired");
    sessionStorage.setItem("hz.token", "session");
    Object.assign(window, { heinzelDesktop: { push: vi.fn(async () => ({ ...REGISTRATION })) } });
    const { calls } = show();
    await registerPush(REGISTRATION as Parameters<typeof registerPush>[0]);
    expect(call(calls, "/api/system/notify/push-register")?.headers.get("Authorization")).toBe("Bearer hzd_paired");
  });

  it("keeps the switch as it was when this device can't register", async () => {
    let asked = 0;
    const push = vi.fn(async () => (asked++ === 0 ? KEYED : { problem: "Notifications are off." }));
    Object.assign(window, { heinzelDesktop: { push } });
    const { user } = show();
    await user.click(await screen.findByRole("switch", { name: ANSWER }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Notifications are off.");
    expect(screen.getByRole("switch", { name: ANSWER })).toHaveAttribute("aria-checked", "true");
    expect(localStorage.getItem("hz.push.answer")).toBeNull();
  });

  it("offers no answering switch while the app gives no action key", async () => {
    Object.assign(window, { heinzelDesktop: { push: vi.fn(async () => ({ ...REGISTRATION, device: PHONE.device })) } });
    show({ devices: [PHONE] });
    expect(await screen.findByRole("button", { name: "Stop pushing to this device" })).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name: ANSWER })).toBeNull();
  });
});

describe("Send to Heinzel from this device", () => {
  const registration = { ...REGISTRATION, action_key: "B".repeat(43), action_scopes: ["attention", "share.send"] };
  const name = "Send to Heinzel from this device";
  const inApp = () => Object.assign(window, { heinzelDesktop: { push: vi.fn(async () => registration) } });

  it("is not offered while the hz feature is off", async () => {
    inApp();
    show();
    expect(await screen.findByRole("switch", { name: "Push to your devices" })).toBeInTheDocument();
    expect(screen.queryByRole("switch", { name })).toBeNull();
  });

  it("switched off, registers without the share scope", async () => {
    inApp();
    const { calls, user, container } = show({ share: true });
    await user.click(await screen.findByRole("switch", { name }));
    await waitFor(() => expect(call(calls, "/api/system/notify/push-register")).toBeDefined());
    const body = await call(calls, "/api/system/notify/push-register")?.clone().json();
    expect(body?.action_scopes).toEqual(["attention"]);
    await expectAccessible(container);
  });
});
