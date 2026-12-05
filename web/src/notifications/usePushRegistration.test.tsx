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

  it("registers again when the app says APNs gave a new token", async () => {
    const { calls } = mount(REGISTRATION);
    await waitFor(() => expect(registers(calls)).toHaveLength(1));
    window.dispatchEvent(new Event("heinzel-push-refresh"));
    await waitFor(() => expect(registers(calls)).toHaveLength(2));
  });

  it("registers nothing while push is off for this workspace", async () => {
    const { push, calls } = mount(null);
    await waitFor(() => expect(push).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(registers(calls)).toHaveLength(0);
  });
});
