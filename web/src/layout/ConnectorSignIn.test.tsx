import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { authorityEpoch, notifyAuthorityChange } from "@/api/token";
import * as browser from "@/lib/browser";
import { mockApi } from "@/test/render";
import { ConnectorSignIn } from "./ConnectorSignIn";

const code = "FICTIONAL-CODE";
const waiting = {
  id: "fictional-flow",
  state: "waiting",
  progress: { url: "https://example.invalid/device", code },
};

function setup(first = "Example", { local = true, brief = false } = {}) {
  vi.spyOn(browser, "isLocalServer").mockReturnValue(local);
  sessionStorage.setItem("hz.token", "fictional-authority");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = (name: string) => (
    <QueryClientProvider client={client}>
      <ConnectorSignIn name={name} title={name === "google" ? "Google" : name} brief={brief} />
    </QueryClientProvider>
  );
  const rendered = render(view(first));
  return { client, ...rendered, provider: () => rendered.rerender(view("Other")) };
}

afterEach(() => {
  sessionStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it.each(["succeeded", "failed", "cancelled", "timed-out", "starting", "missing"])(
  "shows a separate code only while waiting and clears it on %s",
  async (state) => {
    let response: unknown = waiting;
    const { calls } = mockApi({
      "/api/system/connector/connect": waiting,
      "/api/system/connector/flow": () => response,
      "/api/system/connector/open": waiting,
    });
    const { client } = setup();
    const user = userEvent.setup();
    expect(screen.queryByText(code)).not.toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Sign in to Example" }));
    expect(await screen.findByText(code)).toBeVisible();
    expect(screen.getByText(/Enter this code on Example’s sign-in page/)).toBeVisible();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
    await user.click(screen.getByRole("button", { name: "Open Example’s sign-in page" }));
    const writes = calls.filter((call) => call.method === "POST");
    expect(await writes[0]?.json()).toEqual({ name: "Example", wait: false, show: true });
    expect(await writes[1]?.json()).toEqual({ flow: waiting.id });
    response = state === "missing" ? { status: 400, body: { error: "Unknown flow" } } : { ...waiting, state };
    await act(async () => {
      await client.invalidateQueries({ queryKey: ["system", "connector", "flow"] });
    });
    await waitFor(() => expect(screen.queryByText(code)).not.toBeInTheDocument());
    client.clear();
  },
);

it.each(["provider", "authority"])("clears the old code when %s changes", async (change) => {
  const { calls } = mockApi({
    "/api/system/connector/connect": waiting,
    "/api/system/connector/flow": waiting,
  });
  const { provider, client } = setup();
  await userEvent.setup().click(screen.getByRole("button", { name: "Sign in to Example" }));
  expect(await screen.findByText(code)).toBeVisible();
  const before = authorityEpoch();
  act(() => {
    if (change === "provider") provider();
    else {
      sessionStorage.setItem("hz.token", "fictional-replacement");
      notifyAuthorityChange();
    }
  });
  expect(screen.queryByText(code)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Open .*sign-in page/ })).not.toBeInTheDocument();
  expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
  if (change === "authority") expect(authorityEpoch()).not.toBe(before);
  client.clear();
});

it.each([undefined, "", "   "])("does not show entry instructions for an empty code (%s)", async (empty) => {
  const flow = { ...waiting, progress: { ...waiting.progress, code: empty } };
  mockApi({
    "/api/system/connector/connect": flow,
    "/api/system/connector/flow": flow,
  });
  const { client } = setup();
  await userEvent.setup().click(screen.getByRole("button", { name: "Sign in to Example" }));
  expect(await screen.findByRole("button", { name: "Open Example’s sign-in page" })).toBeVisible();
  expect(screen.queryByText(/Enter this code/)).not.toBeInTheDocument();
  client.clear();
});

const googleGrant = (id: string, title: string, defaultGrant: boolean) => ({
  grant: {
    id,
    title,
    explanation: `Allows ${title}`,
    default: defaultGrant,
    capability: null,
    modes: [id.endsWith("write") ? "write" : "read"],
    scopes: [],
  },
  state: "unknown",
  needed: false,
});
const googleGrants = [
  googleGrant("docs-read", "Read Docs", true),
  googleGrant("calendar-read", "Read Calendar", true),
  googleGrant("mail-read", "Read Gmail", false),
  googleGrant("calendar-write", "Change Calendar", false),
  googleGrant("docs-write", "Change Docs", false),
  googleGrant("mail-write", "Change Gmail", false),
];
const googleAccess = (grants: unknown[] = googleGrants, tool = "ready") => ({
  name: "google",
  title: "Google",
  status: { signed_in: false, account: "", grants, tool, install: "", problem: "", live: false },
  flow: null,
  message: "",
});

it.each([false, true])(
  "requests only the chosen Google access and asks nothing before it (custom: %s)",
  async (custom) => {
    const { calls } = mockApi({
      "/api/system/connector/access": googleAccess(),
      "/api/system/connector/connect": { ...waiting, progress: { ...waiting.progress, code: "" } },
      "/api/system/connector/flow": waiting,
    });
    const { client } = setup("google");
    const user = userEvent.setup();
    expect(await screen.findByText(/Google Docs, Sheets, Slides, Drive, Calendar and Gmail/)).toBeVisible();
    const primary = screen.getByRole("button", { name: "Sign in to Google with read and write access" });
    expect(primary).toBeEnabled();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    if (custom) {
      await user.click(screen.getByRole("button", { name: "Customize permissions" }));
      expect(screen.getByText(/Select any optional permissions you want to keep/)).toBeVisible();
      const docsRead = screen.getByRole("checkbox", { name: /Read Docs/ });
      expect(docsRead).toBeChecked();
      expect(docsRead).toBeDisabled();
      expect(screen.getByRole("checkbox", { name: /Read Gmail/ })).not.toBeChecked();
      expect(screen.getByRole("checkbox", { name: /Change Docs/ })).not.toBeChecked();
      await user.click(screen.getByRole("checkbox", { name: /Change Calendar/ }));
      await user.click(screen.getByRole("button", { name: "Sign in to Google with selected permissions" }));
    } else await user.click(primary);
    await screen.findByRole("button", { name: "Open Google’s sign-in page" });
    const writes = calls.filter((call) => call.method === "POST");
    expect(writes).toHaveLength(1);
    expect(await writes[0]?.json()).toEqual({
      name: "google",
      allow: custom ? ["calendar-write"] : googleGrants.map(({ grant }) => grant.id),
      wait: false,
      show: true,
    });
    client.clear();
  },
);

it("does not offer one-click Google access when a read or write permission is missing", async () => {
  mockApi({ "/api/system/connector/access": googleAccess(googleGrants.slice(0, 5)) });
  const { client } = setup("google");
  await screen.findByText(/Google Docs, Sheets/);
  expect(screen.getByRole("button", { name: "Sign in to Google with read and write access" })).toBeDisabled();
  client.clear();
});

const chatGrant = (id: string, title: string, state: string, needed: boolean, scopes: string[]) => ({
  grant: {
    id,
    title,
    explanation: `${title}, explained.`,
    capability: "chat",
    modes: ["write"],
    scopes,
    default: false,
  },
  state,
  needed,
});
const exampleAccess = (status: Record<string, unknown>) => ({
  name: "example",
  title: "example",
  status: {
    signed_in: true,
    account: "Fictional Co",
    grants: [
      chatGrant("chat-write", "Message you", "granted", true, ["chat:write"]),
      chatGrant("people-email", "Find people by email address", "missing", true, ["users:read.email"]),
      chatGrant("extra", "Something optional", "missing", false, ["extra:read"]),
    ],
    tool: "ready",
    install: "",
    problem: "",
    live: true,
    configure: "",
    configure_url: "",
    ...status,
  },
  flow: null,
  message: "",
});

it("names the permission a feature needs and asks the vendor for exactly it in one click", async () => {
  const { calls } = mockApi({
    "/api/system/connector/access": exampleAccess({}),
    "/api/system/connector/connect": waiting,
    "/api/system/connector/flow": waiting,
  });
  const { client } = setup("example");
  expect(await screen.findByText("example needs more permission")).toBeVisible();
  expect(screen.getByText("Find people by email address")).toBeVisible();
  expect(screen.getByText(/users:read\.email/)).toBeVisible();
  expect(screen.getByText("Find people by email address, explained.")).toBeVisible();
  expect(screen.queryByText("Something optional")).not.toBeInTheDocument();
  const reads = calls.filter((call) => call.method === "GET" && call.url.includes("/connector/access"));
  expect(new URL(reads[0]?.url ?? "http://x").searchParams.get("live")).toBe("true");
  await userEvent.setup().click(screen.getByRole("button", { name: "Allow in example" }));
  await screen.findByRole("button", { name: "Open example’s sign-in page" });
  const writes = calls.filter((call) => call.method === "POST");
  expect(await writes[0]?.json()).toEqual({ name: "example", allow: ["people-email"], wait: false, show: true });
  client.clear();
});

it("offers no extra permission before a sign-in or when nothing needed is missing", async () => {
  mockApi({ "/api/system/connector/access": exampleAccess({ signed_in: false }) });
  const { client } = setup("example");
  expect(await screen.findByRole("button", { name: "Sign in to example" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: "Allow in example" })).not.toBeInTheDocument();
  client.clear();
});

it("says what only the vendor's settings can change, links there, and holds a sign-in that can't run", async () => {
  mockApi({
    "/api/system/connector/access": exampleAccess({
      tool: "missing",
      install: "Store the app's Client Secret first.",
      configure: "Add the Redirect URL http://localhost:8749/auth/slack and save.",
      configure_url: "https://example.invalid/apps/A0APP0001/oauth",
    }),
  });
  const { client } = setup("example");
  expect(await screen.findByText("Change this in example first")).toBeVisible();
  expect(screen.getByText(/http:\/\/localhost:8749\/auth\/slack/)).toBeVisible();
  expect(screen.getByText("Store the app's Client Secret first.")).toBeVisible();
  const link = screen.getByRole("link", { name: "Open example’s settings" });
  expect(link).toHaveAttribute("href", "https://example.invalid/apps/A0APP0001/oauth");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(screen.getByRole("button", { name: "Sign in to example" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Allow in example" })).toBeDisabled();
  client.clear();
});

const page = { url: "https://example.invalid/consent", finish_on: "host" };

it("on a card one press asks Google for everything it is used for, as `hz setup google` does", async () => {
  const { calls } = mockApi({
    "/api/system/connector/access": { ...googleAccess(), computer: "Kitchen Mac" },
    "/api/system/connector/connect": { id: "one-press", state: "starting" },
    "/api/system/connector/flow": { id: "one-press", state: "waiting", opened: true, progress: page },
  });
  const { client } = setup("google", { brief: true });
  expect(await screen.findByText(/Google asks for read and write access/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Customize permissions" })).not.toBeInTheDocument();
  await userEvent.setup().click(screen.getByRole("button", { name: "Sign in to Google" }));
  expect(await screen.findByText(/^Google’s page is open in your browser\./)).toBeVisible();
  const writes = calls.filter((call) => call.method === "POST");
  expect(writes).toHaveLength(1);
  expect(await writes[0]?.json()).toEqual({
    name: "google",
    allow: googleGrants.map(({ grant }) => grant.id),
    wait: false,
    show: true,
  });
  client.clear();
});

it("takes over a sign-in another device started, and can cancel it", async () => {
  const running = { id: "started-elsewhere", state: "waiting", opened: true, progress: page };
  const { calls } = mockApi({
    "/api/system/connector/access": { ...googleAccess(), computer: "Kitchen Mac", flow: running },
    "/api/system/connector/flow": running,
    "/api/system/connector/cancel": { ...running, state: "cancelled" },
  });
  const { client } = setup("google", { brief: true, local: false });
  expect(await screen.findByText(/^Go to “Kitchen Mac”/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Sign in to Google" })).not.toBeInTheDocument();
  await userEvent.setup().click(screen.getByRole("button", { name: "Cancel" }));
  const writes = calls.filter((call) => call.method === "POST");
  expect(writes.map((call) => new URL(call.url).pathname)).toEqual(["/api/system/connector/cancel"]);
  expect(await writes[0]?.json()).toEqual({ flow: "started-elsewhere" });
  client.clear();
});

it("follows one from another device also after its own has ended", async () => {
  const running = { id: "started-elsewhere", state: "waiting", opened: true, progress: page };
  let flow: unknown = null;
  mockApi({
    "/api/system/connector/access": () => ({ ...googleAccess(), computer: "Kitchen Mac", flow }),
    "/api/system/connector/connect": { id: "mine", state: "starting" },
    "/api/system/connector/flow": (request: Request) =>
      request.url.includes("mine") ? { id: "mine", state: "cancelled" } : running,
  });
  const { client } = setup("google", { brief: true, local: false });
  await userEvent.setup().click(await screen.findByRole("button", { name: "Sign in to Google" }));
  expect(await screen.findByText(/cancelled/i)).toBeVisible();
  flow = running;
  await client.invalidateQueries({ queryKey: ["system", "connector", "access"] });
  expect(await screen.findByText(/^Go to “Kitchen Mac”/)).toBeVisible();
  client.clear();
});

it("says when no browser opened there, and offers to try again", async () => {
  mockApi({
    "/api/system/connector/access": { ...googleAccess(), computer: "Kitchen Mac" },
    "/api/system/connector/connect": { id: "unseen", state: "starting" },
    "/api/system/connector/flow": { id: "unseen", state: "waiting", opened: false, progress: page },
  });
  const { client } = setup("google", { brief: true, local: false });
  await userEvent.setup().click(await screen.findByRole("button", { name: "Sign in to Google" }));
  expect(await screen.findByText(/^No browser opened on “Kitchen Mac”/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Open Google’s sign-in page" })).toBeVisible();
  client.clear();
});

it("opens a page that finishes anywhere right in the browser at hand", async () => {
  mockApi({
    "/api/system/connector/connect": { id: "device", state: "starting" },
    "/api/system/connector/flow": {
      id: "device",
      state: "waiting",
      progress: { url: "https://example.invalid/device", code, finish_on: "anywhere" },
    },
  });
  const { client } = setup("Example", { local: false });
  await userEvent.setup().click(await screen.findByRole("button", { name: "Sign in to Example" }));
  const link = await screen.findByRole("link", { name: "Open Example’s sign-in page" });
  expect(link).toHaveAttribute("href", "https://example.invalid/device");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(screen.getByText(code)).toBeVisible();
  client.clear();
});

it("reads the calendar and the checks again by itself once it worked", async () => {
  const { calls } = mockApi({
    "/api/system/connector/access": { ...googleAccess(), computer: "Kitchen Mac" },
    "/api/system/connector/connect": { id: "worked", state: "starting" },
    "/api/system/connector/flow": { id: "worked", state: "succeeded", message: "Signed in to Google." },
  });
  const { client } = setup("google", { brief: true });
  const again = vi.spyOn(client, "invalidateQueries");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Sign in to Google" }));
  expect(await screen.findByText("Signed in to Google.")).toBeVisible();
  await waitFor(() =>
    expect(again.mock.calls.map(([filter]) => filter?.queryKey)).toEqual(
      expect.arrayContaining([["org"], ["system", "doctor"], ["system", "connector", "list"]]),
    ),
  );
  // hz keeps the calendar's last answer for half a minute: these reads ask for a new one.
  const read = calls.filter((call) => call.method === "GET" && call.url.includes("/connector/access")).at(-1);
  expect(read?.headers.get("X-Heinzel-Afresh")).toBe("1");
  client.clear();
});

it("says on a card why the sign-in ends every week, and what to change at the vendor before the next one", async () => {
  const access = googleAccess();
  mockApi({
    "/api/system/connector/access": {
      ...access,
      status: {
        ...access.status,
        problem: "Google ended this sign-in. It counts as a test there, and then it ends after 7 days.",
        configure: "Open Google's settings and press Publish app there. You do this once.",
        configure_url: "https://example.invalid/audience",
      },
    },
  });
  const { client } = setup("google", { brief: true });
  const button = await screen.findByRole("button", { name: "Sign in to Google" });
  await waitFor(() => expect(button).toBeEnabled());
  expect(screen.getByText(/it ends after 7 days/)).toBeVisible();
  // First there, then here: a sign-in made before keeps its end.
  const advice = screen.getByText(/press Publish app there/);
  expect(advice.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole("link", { name: "Open Google’s settings" })).toHaveAttribute(
    "href",
    "https://example.invalid/audience",
  );
  client.clear();
});
