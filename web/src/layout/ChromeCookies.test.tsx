import { QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { ChromeCookies } from "./ChromeCookies";

const STATUS = { supported: true, desktop: true };
/** What the press in the Mac app's window gave this dialog. */
const GRANT = "g".repeat(43);
const PROFILES = {
  supported: true,
  desktop: true,
  grant: GRANT,
  profiles: [
    { id: "Default", name: "Person" },
    { id: "Profile 1", name: "Work" },
  ],
};
const SITES = {
  profile: "Default",
  grant: GRANT,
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
  const client = queryClient();
  const view = render(
    <QueryClientProvider client={client}>
      <ChromeCookies />
    </QueryClientProvider>,
  );
  return { ...view, client };
}

it("lists the sites, ticks none, keeps sensitive ones out of Select all and imports only the ticked", async () => {
  let imported = { sites: [] as object[] };
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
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
  expect(within(dialog).getByText(/it can read all of Chrome's data until you switch that off again/)).toBeVisible();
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
  expect(await call?.json()).toEqual({ profile: "Default", site: ["example.org"], grant: GRANT });
  expect(await screen.findByText("1 site imported from Chrome")).toBeVisible();
});

it("removes one imported site on its own", async () => {
  let sites = [
    { site: "example.org", cookies: 3, profile: "Default", at: "2026-11-28T10:00:00Z" },
    { site: "example.co.uk", cookies: 1, profile: "Default", at: "2026-11-28T10:00:00Z" },
  ];
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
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
    "/api/ui/browser/cookie/status": STATUS,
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

it("says it is not available where the computer cannot import, and why, in words", async () => {
  mockApi({
    "/api/ui/browser/cookie/status": { supported: false, reason: "Importing from Chrome works on macOS only." },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  expect(await screen.findByText("Not available on this computer")).toBeVisible();
  expect(screen.getByText("Importing from Chrome works on macOS only.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Import from Chrome…" })).toBeNull();
});

it("disables Import and says why while the Mac app, which alone imports, is not connected", async () => {
  mockApi({
    "/api/ui/browser/cookie/status": { ...STATUS, desktop: false },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  const button = await screen.findByRole("button", { name: "Import from Chrome…" });
  expect(button).toBeDisabled();
  expect(screen.getByText(/Only the Heinzel Mac app imports sign-ins from Chrome/)).toBeVisible();
});

it("keeps Import on when the desktop app is connected", async () => {
  mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  expect(await screen.findByRole("button", { name: "Import from Chrome…" })).toBeEnabled();
  expect(screen.queryByText(/needs the Heinzel desktop app/)).toBeNull();
});

it("tells the person when hz does not answer instead of hiding the section", async () => {
  mockApi({
    "/api/ui/browser/cookie/status": { status: 403, body: { error: "Only you can start importing" } },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  expect(await screen.findByRole("alert")).toHaveTextContent("Chrome's sign-ins could not be read");
});

/** The paths asked so far, of those that make hz look at Chrome's data. */
const looks = (api: ReturnType<typeof mockApi>) =>
  api.calls.map((request) => new URL(request.url).pathname).filter((path) => /cookie\/(profiles|preview)$/.test(path));

it("looks at Chrome's data only once the person opens the import, and never because something refreshes", async () => {
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/profiles": PROFILES,
    "/api/ui/browser/cookie/imported": { sites: [] },
    "/api/ui/browser/cookie/preview": SITES,
  });
  const { client } = mount();
  const open = await screen.findByRole("button", { name: "Import from Chrome…" });
  await act(() => client.invalidateQueries());
  expect(looks(api)).toEqual([]);
  fireEvent.click(open);
  await within(await screen.findByRole("dialog")).findByText("example.org");
  const once = ["/api/ui/browser/cookie/profiles", "/api/ui/browser/cookie/preview"];
  expect(looks(api)).toEqual(once);
  await act(() => client.invalidateQueries());
  await act(() => client.refetchQueries());
  expect(looks(api)).toEqual(once);
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  // Opened again, even at once, it is a new look: the person may have changed the setting meanwhile.
  fireEvent.click(open);
  await within(await screen.findByRole("dialog")).findByText("example.org");
  expect(looks(api)).toEqual([...once, ...once]);
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  await act(() => client.invalidateQueries());
  expect(looks(api)).toEqual([...once, ...once]);
});

const BLOCKED =
  "macOS keeps Heinzel out of Chrome's data: allow it in System Settings, Privacy & Security, Files & Folders, then try again.";

it("says in words that macOS keeps Heinzel out and where to allow it, and reads again on Try again only", async () => {
  let allowed = false;
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/profiles": () =>
      allowed ? PROFILES : { supported: true, desktop: true, reason: BLOCKED, profiles: [] },
    "/api/ui/browser/cookie/imported": { sites: [] },
    "/api/ui/browser/cookie/preview": SITES,
  });
  const view = mount();
  fireEvent.click(await screen.findByRole("button", { name: "Import from Chrome…" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(BLOCKED);
  expect(screen.queryByText("Not available on this computer")).toBeNull();
  expect(within(dialog).queryByRole("button", { name: "Import" })).toBeNull();
  await expectAccessible(view.container);
  expect(looks(api)).toEqual(["/api/ui/browser/cookie/profiles"]);
  allowed = true;
  fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
  expect(await within(dialog).findByText("example.org")).toBeVisible();
  expect(within(dialog).queryByRole("alert")).toBeNull();
  expect(within(dialog).getByRole("button", { name: "Import" })).toBeDisabled();
});

it("brings the grant of one press along in the body, keeps it nowhere and forgets it when the dialog closes", async () => {
  let given = 0;
  const later = "h".repeat(43);
  let release = () => {};
  const pressed = new Promise<void>((resolve) => {
    release = resolve;
  });
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/profiles": async () => {
      await pressed;
      given += 1;
      return PROFILES;
    },
    "/api/ui/browser/cookie/imported": { sites: [] },
    // The five minutes were over, so the person pressed once more: the newer grant goes along from here on.
    "/api/ui/browser/cookie/preview": () => ({ ...SITES, grant: later }),
    "/api/ui/browser/cookie/import": { status: 400, body: { error: "no" } },
  });
  const { client } = mount();
  const open = await screen.findByRole("button", { name: "Import from Chrome…" });
  fireEvent.click(open);
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/The Heinzel app asks you first, in its own window: press Show there/)).toBeVisible();
  release();
  fireEvent.click(await within(dialog).findByRole("checkbox", { name: /example\.org/ }));
  fireEvent.click(within(dialog).getByRole("button", { name: "Import" }));
  await within(dialog).findByRole("alert");
  const sent = async () =>
    Promise.all(
      api.calls
        .filter((request) => request.method === "POST")
        .map(async (request) => [
          new URL(request.url).pathname.split("/").at(-1),
          (await request.clone().json()).grant,
        ]),
    );
  expect(await sent()).toEqual([
    ["profiles", null],
    ["preview", GRANT],
    ["import", later],
  ]);
  const kept = [
    JSON.stringify(
      client
        .getQueryCache()
        .getAll()
        .map((query) => query.state),
    ),
    ...api.calls.map((request) => request.url),
    JSON.stringify({ ...localStorage }),
    JSON.stringify({ ...sessionStorage }),
    document.body.innerHTML,
  ].join();
  expect(kept).not.toContain(GRANT);
  expect(kept).not.toContain(later);
  fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  fireEvent.click(open);
  await waitFor(() => expect(given).toBe(2));
  expect((await sent()).filter(([name]) => name === "profiles")).toEqual([
    ["profiles", null],
    ["profiles", null],
  ]);
});

it("shows no list when the person says no in the app's window, and asks anew on Try again only", async () => {
  const no = "Nothing was shown: you did not allow it in the Heinzel Mac app's window.";
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/profiles": { supported: true, desktop: true, reason: no, profiles: [], grant: null },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Import from Chrome…" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(no);
  expect(within(dialog).queryByRole("checkbox")).toBeNull();
  expect(looks(api)).toHaveLength(1);
  fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(looks(api)).toHaveLength(2));
});

it("says why the sites cannot be listed without a second read of its own", async () => {
  const api = mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/profiles": PROFILES,
    "/api/ui/browser/cookie/imported": { sites: [] },
    "/api/ui/browser/cookie/preview": { status: 500, body: { error: BLOCKED } },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Import from Chrome…" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(BLOCKED);
  expect(looks(api)).toEqual(["/api/ui/browser/cookie/profiles", "/api/ui/browser/cookie/preview"]);
  fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(looks(api)).toHaveLength(3));
});

it("says that a Mac without Chrome has nothing to import from", async () => {
  mockApi({
    "/api/ui/browser/cookie/status": STATUS,
    "/api/ui/browser/cookie/profiles": {
      supported: false,
      desktop: true,
      reason: "Google Chrome is not set up for you",
    },
    "/api/ui/browser/cookie/imported": { sites: [] },
  });
  mount();
  fireEvent.click(await screen.findByRole("button", { name: "Import from Chrome…" }));
  const alert = await within(await screen.findByRole("dialog")).findByRole("alert");
  expect(alert).toHaveTextContent("Not available on this computer");
  expect(alert).toHaveTextContent("Google Chrome is not set up for you");
});
