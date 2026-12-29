import { render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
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

function mount(status: unknown) {
  const push = vi.fn(async () => status);
  Object.assign(window, { heinzelDesktop: { push } });
  const { calls } = mockApi({ "/api/system/notify/push-register": () => ({ devices: [] }) });
  render(
    <Providers client={queryClient()}>
      <Probe />
    </Providers>,
  );
  return { push, calls };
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

    it("registers nothing when the app has no key to give", async () => {
      localStorage.setItem("hz.device", "hzd_paired");
      const { push, calls } = mountKey(null);
      await waitFor(() => expect(push).toHaveBeenCalledWith({ action: "key", paired: true, widgets: WIDGETS }));
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(registers(calls)).toHaveLength(0);
    });
  });
});
