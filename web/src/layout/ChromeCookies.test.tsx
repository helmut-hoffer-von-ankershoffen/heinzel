import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { ChromeCookies } from "./ChromeCookies";

const PROFILES = {
  supported: true,
  profiles: [
    { id: "Default", name: "Person" },
    { id: "Profile 1", name: "Work" },
  ],
};
const SITES = {
  profile: "Default",
  skipped: 0,
  sites: [
    { site: "example.org", cookies: 3, category: null, imported: false },
    { site: "gmail.com", cookies: 2, category: "email", imported: false },
    { site: "mybank.de", cookies: 1, category: "money", imported: false },
  ],
};

afterEach(() => vi.unstubAllGlobals());

function mount() {
  sessionStorage.setItem("hz.token", "test-token");
  return render(
    <QueryClientProvider client={queryClient()}>
      <ChromeCookies />
    </QueryClientProvider>,
  );
}

it("lists the sites, ticks none, keeps sensitive ones out of Select all and imports only the ticked", async () => {
  let imported = { sites: [] as object[] };
  const api = mockApi({
    "/api/ui/browser/cookie/profiles": PROFILES,
    "/api/ui/browser/cookie/imported": () => imported,
    "/api/ui/browser/cookie/preview": SITES,
    "/api/ui/browser/cookie/import": () => {
      imported = { sites: [{ site: "example.org", cookies: 3, profile: "Default", at: "2026-11-28T10:00:00Z" }] };
      return { profile: "Default", sites: [{ site: "example.org", imported: 3, skipped: 0 }], imported: 3, skipped: 0 };
    },
  });
  const view = mount();
  expect(await screen.findByText("No Chrome sign-ins imported")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Import from Chrome…" }));
  const dialog = await screen.findByRole("dialog", { name: "Import sign-ins from Chrome" });
  await within(dialog).findByText("example.org");
  expect(
    within(dialog).getByText(
      /Heinzels and other agents that use the built-in browser can then act as you on these sites\./,
    ),
  ).toBeVisible();
  expect(within(dialog).getByText(/macOS asks for Chrome's key and names Heinzel/)).toBeVisible();
  expect(within(dialog).getByText(/Access Control, and remove Python/)).toBeVisible();
  expect(within(dialog).getByText("Email")).toBeVisible();
  expect(within(dialog).getByText("Bank or payments")).toBeVisible();
  expect(
    within(dialog)
      .getAllByRole("checkbox")
      .every((box) => !(box as HTMLInputElement).checked),
  ).toBe(true);
  expect(within(dialog).getByRole("button", { name: "Import" })).toBeDisabled();
  fireEvent.click(within(dialog).getByRole("button", { name: "Select all without a badge" }));
  expect(within(dialog).getByText("1 of 3 selected")).toBeVisible();
  expect(within(dialog).getByRole("checkbox", { name: /gmail\.com/ })).not.toBeChecked();
  await expectAccessible(view.container);
  fireEvent.click(within(dialog).getByRole("button", { name: "Import" }));
  expect(await screen.findByText("Imported 3 cookies for 1 site")).toBeVisible();
  expect(screen.queryByRole("dialog")).toBeNull();
  const call = api.calls.find((request) => new URL(request.url).pathname === "/api/ui/browser/cookie/import");
  expect(await call?.json()).toEqual({ profile: "Default", site: ["example.org"] });
  expect(await screen.findByText("1 site imported from Chrome")).toBeVisible();
});

it("removes one imported site on its own", async () => {
  let sites = [
    { site: "example.org", cookies: 3, profile: "Default", at: "2026-11-28T10:00:00Z" },
    { site: "example.co.uk", cookies: 1, profile: "Default", at: "2026-11-28T10:00:00Z" },
  ];
  const api = mockApi({
    "/api/ui/browser/cookie/profiles": PROFILES,
    "/api/ui/browser/cookie/imported": () => ({ sites }),
    "/api/ui/browser/cookie/remove": () => {
      sites = sites.filter((item) => item.site !== "example.org");
      return { sites: ["example.org"], cookies: 3 };
    },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Remove example.org" }));
  expect(
    await screen.findByText("Removed the cookies imported for example.org from the built-in browser"),
  ).toBeVisible();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Remove example.org" })).toBeNull());
  expect(screen.getByRole("button", { name: "Remove example.co.uk" })).toBeVisible();
  const call = api.calls.find((request) => new URL(request.url).pathname === "/api/ui/browser/cookie/remove");
  expect(await call?.json()).toEqual({ site: ["example.org"], every: false });
});

it("says why an import failed and keeps the dialog open", async () => {
  mockApi({
    "/api/ui/browser/cookie/profiles": PROFILES,
    "/api/ui/browser/cookie/imported": { sites: [] },
    "/api/ui/browser/cookie/preview": SITES,
    "/api/ui/browser/cookie/import": {
      status: 400,
      body: { error: "macOS did not allow reading Chrome's Safe Storage password, so nothing was imported." },
    },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Import from Chrome…" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(await within(dialog).findByRole("checkbox", { name: /example\.org/ }));
  fireEvent.click(within(dialog).getByRole("button", { name: "Import" }));
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(/macOS did not allow/);
});

it("says it is not available where the computer cannot import", async () => {
  mockApi({
    "/api/ui/browser/cookie/profiles": { supported: false, reason: "Importing from Chrome works on macOS only." },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  expect(await screen.findByText("Not available on this computer")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Import from Chrome…" })).toBeNull();
});

it("disables Import and says why while the Mac app, which alone imports, is not connected", async () => {
  mockApi({
    "/api/ui/browser/cookie/profiles": { ...PROFILES, desktop: false },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  const button = await screen.findByRole("button", { name: "Import from Chrome…" });
  expect(button).toBeDisabled();
  expect(screen.getByText(/Only the Heinzel Mac app imports sign-ins from Chrome/)).toBeVisible();
});

it("keeps Import on when the desktop app is connected", async () => {
  mockApi({
    "/api/ui/browser/cookie/profiles": { ...PROFILES, desktop: true },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  expect(await screen.findByRole("button", { name: "Import from Chrome…" })).toBeEnabled();
  expect(screen.queryByText(/needs the Heinzel desktop app/)).toBeNull();
});

it("tells the person when Chrome's profiles cannot be read instead of hiding the section", async () => {
  mockApi({
    "/api/ui/browser/cookie/profiles": { status: 403, body: { error: "Only you can start importing" } },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  expect(await screen.findByRole("alert")).toHaveTextContent("Chrome's sign-ins could not be read");
});
