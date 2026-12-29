import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SchemaNotice } from "@/api/client";
import { keys } from "@/api/keys";
import { askDoctorAgain } from "@/api/queries";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { TodayNotifications } from "./TodayNotifications";

const release: SchemaNotice = {
  id: "20261107T143100000000Z-abc123",
  kind: "release",
  title: "hz 0.9.28 is available",
  body: "You have 0.9.27; `hz system changelog --newer` says what it brings.",
  route: "/doctor",
  command: "hz system update",
  key: "release:0.9.28",
  urgent: false,
  at: "2026-11-07T14:31:00Z",
  due: "2026-11-07T14:31:00Z",
  popup: true,
  with_sound: false,
  person_only: false,
  held: null,
  delivered_by: null,
  delivered_at: null,
  resolve_when: { installed_version_at_least: "0.9.28" },
};

afterEach(() => {
  localStorage.removeItem("hz.notify.seen");
  vi.unstubAllGlobals();
});

describe("Today's notifications", () => {
  it.each(["hz:notice", "hz:notices"])("drops a resolved notice on %s without marking it read", async (event) => {
    let resolved = false;
    mockApi({
      "/api/system/notify/list": () => ({ notices: resolved ? [] : [release], waiting: 0, native: "" }),
    });
    render(
      <Providers client={queryClient()}>
        <MemoryRouter>
          <ul>
            <TodayNotifications />
          </ul>
        </MemoryRouter>
      </Providers>,
    );
    const row = await screen.findByRole("link", { name: /hz 0\.9\.28 is available/ });
    expect(row).toBeVisible();
    // A navigation row with a chevron, not a prose link.
    expect(row).toHaveAttribute("data-nav-row");
    expect(row.querySelector("svg[aria-hidden]")).not.toBeNull();
    expect(screen.getByRole("heading", { name: /notifications/i })).toBeVisible();

    resolved = true; // installed >= announced: the list no longer carries it
    window.dispatchEvent(new Event(event));
    await waitFor(() => expect(screen.queryByRole("link", { name: /hz 0\.9\.28 is available/ })).toBeNull());
    expect(screen.queryByRole("heading", { name: /notifications/i })).toBeNull();
    expect(localStorage.getItem("hz.notify.seen")).toBeNull(); // read stays the person's own action
  });

  it("drops the doctor's notice once a check it names is solved, though another still fails", async () => {
    const doctor: SchemaNotice = {
      ...release,
      kind: "doctor",
      title: "Your profile isn't complete",
      key: "doctor:degraded:org: profile|system.daemon: disk",
      resolve_when: { checks_up: ["org: profile", "system.daemon: disk"] },
    };
    let profile = "degraded";
    mockApi({
      "/api/system/notify/list": { notices: [doctor], waiting: 0, native: "" },
      "/api/system/doctor": () => ({
        status: "degraded",
        checks: {
          org: [{ name: "profile", status: profile }],
          "system.daemon": [{ name: "disk", status: "degraded" }],
        },
        headline: null,
      }),
    });
    const client = queryClient();
    render(
      <Providers client={client}>
        <MemoryRouter>
          <ul>
            <TodayNotifications />
          </ul>
        </MemoryRouter>
      </Providers>,
    );
    expect(await screen.findByRole("link", { name: /Your profile isn't complete/ })).toBeVisible();
    await waitFor(() => expect(client.getQueryData(keys.system.doctor)).toBeDefined());
    expect(screen.getByRole("link", { name: /Your profile isn't complete/ })).toBeVisible();
    profile = "up";
    await askDoctorAgain(client);
    await waitFor(() => expect(screen.queryByRole("link", { name: /Your profile isn't complete/ })).toBeNull());
  });
});
