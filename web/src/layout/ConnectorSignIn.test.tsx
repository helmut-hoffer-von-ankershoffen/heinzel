import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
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

const about = (id: string, capability: string, state = "unknown") => ({
  grant: {
    id,
    title: id,
    explanation: `Allows ${id}`,
    default: ["docs-read", "calendar-read"].includes(id),
    capability,
    modes: [id.endsWith("write") ? "write" : "read"],
    scopes: [],
  },
  state,
  needed: false,
});
const googleGrants = [
  about("docs-read", "documents"),
  about("calendar-read", "calendar"),
  about("mail-read", "mail"),
  about("calendar-write", "calendar"),
  about("docs-write", "documents"),
  about("mail-write", "mail"),
];
const googleAccess = (grants: unknown[] = googleGrants, tool = "ready") => ({
  name: "google",
  title: "Google",
  status: { signed_in: false, account: "", grants, tool, install: "", problem: "", live: false },
  flow: null,
  message: "",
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

const asking = (asks: string[], remembered = true, grants: unknown[] = googleGrants) => ({
  "/api/system/connector/access": { ...googleAccess(grants), asks, remembered, computer: "Kitchen Mac" },
  "/api/system/connector/connect": { id: "pressed", state: "starting" },
  "/api/system/connector/flow": { id: "pressed", state: "waiting", opened: true, progress: page },
});
const READING = ["docs-read", "calendar-read"];
type Calls = ReturnType<typeof mockApi>["calls"];
const pressed = async (calls: Calls) => {
  expect(await screen.findByText(/^Google’s page is open in your browser\./)).toBeVisible();
  const writes = calls.filter((call) => call.method === "POST");
  expect(writes).toHaveLength(1);
  return writes[0]?.json();
};

describe.each([true, false])("what Google is asked for, on a card: %s", (brief) => {
  it("is what was allowed last time, said in one line, and one press asks for no more", async () => {
    const { calls } = mockApi(asking(READING));
    const { client } = setup("google", { brief });
    expect(await screen.findByText(/^Files and calendar, read only/)).toBeVisible();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Sign in to Google" }));
    // Nothing is named here: hz asks for what it said.
    expect(await pressed(calls)).toEqual({ name: "google", wait: false, show: true });
    client.clear();
  });

  it.each([
    ["Read only: sign in to Google", READING],
    ["Read and change: sign in to Google", [...READING, "calendar-write", "docs-write"]],
  ])("is asked first when nobody knows what was allowed: %s", async (button, allow) => {
    const { calls } = mockApi(asking(READING, false));
    const { client } = setup("google", { brief });
    expect(await screen.findByText("Read only, or read and change?")).toBeVisible();
    // Mail may have been allowed before too: it is not taken away without a word.
    expect(screen.getByText(/^For files and calendar\..* Not asked for: mail\.$/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Sign in to Google" })).not.toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: button }));
    expect(await pressed(calls)).toEqual({ name: "google", allow, wait: false, show: true });
    client.clear();
  });

  it("can be chosen one by one, also before anything is known", async () => {
    const { calls } = mockApi(asking(READING, false));
    const { client } = setup("google", { brief });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Choose each: what Google is asked for" }));
    await user.click(screen.getByRole("checkbox", { name: /mail-read/ }));
    expect(screen.getByText(/^Files, calendar and mail, read only/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Sign in to Google" }));
    expect(await pressed(calls)).toEqual({ name: "google", allow: [...READING, "mail-read"], wait: false, show: true });
    client.clear();
  });

  it("can be changed, starting from last time", async () => {
    const { calls } = mockApi(asking([...READING, "calendar-write"]));
    const { client } = setup("google", { brief });
    const user = userEvent.setup();
    expect(await screen.findByText(/^Files and calendar, read only; change calendar/)).toBeVisible();
    const change = screen.getByRole("button", { name: "Change what Google is asked for" });
    expect(change).toHaveAttribute("aria-expanded", "false");
    await user.click(change);
    expect(screen.getByRole("checkbox", { name: /docs-read/ })).toBeDisabled(); // the connector needs it anyway
    await user.click(screen.getByRole("checkbox", { name: /calendar-write/ }));
    expect(screen.getByText(/^Files and calendar, read only ·/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Sign in to Google" }));
    expect(await pressed(calls)).toEqual({ name: "google", allow: READING, wait: false, show: true });
    client.clear();
  });
});

it("says when everything asked for may be changed", async () => {
  mockApi(asking(googleGrants.map(({ grant }) => grant.id)));
  const { client } = setup("google", { brief: true });
  expect(await screen.findByText(/^Files, calendar and mail, read and change/)).toBeVisible();
  client.clear();
});

it("asks nothing first when the vendor says itself what holds", async () => {
  const told = [about("docs-read", "documents", "granted"), about("docs-write", "documents", "missing")];
  mockApi(asking(["docs-read"], false, told));
  const { client } = setup("google", { brief: true });
  expect(await screen.findByText(/^Files, read only/)).toBeVisible();
  expect(screen.queryByText("Read only, or read and change?")).not.toBeInTheDocument();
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
    "/api/system/connector/flow": {
      id: "worked",
      state: "succeeded",
      message: "Signed in to Google.",
      account: "mira@example.com",
    },
  });
  const { client } = setup("google", { brief: true });
  const again = vi.spyOn(client, "invalidateQueries");
  await userEvent.setup().click(await screen.findByRole("button", { name: "Sign in to Google" }));
  // Whose account it is, so that a strange one is noticed.
  expect(await screen.findByText("Signed in to Google. The account is mira@example.com.")).toBeVisible();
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

it("takes a secret no sign-in can fetch in a password field, sends it once and forgets it (t3h2)", async () => {
  const access = {
    name: "Example",
    title: "Example",
    status: {
      signed_in: true,
      grants: [],
      tool: "ready",
      secrets: [{ name: "button-token", title: "Token for buttons", hint: "From the app’s page.", stored: false }],
    },
  };
  const { calls } = mockApi({
    "/api/system/connector/access": access,
    "/api/system/connector/store-secret": access,
  });
  const { client } = setup();
  const user = userEvent.setup();
  const field = await screen.findByLabelText(/Token for buttons/);
  expect(field).toHaveAttribute("type", "password");
  await user.type(field, "pasted-value");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(field).toHaveValue(""));
  const sent = calls.find((call) => new URL(call.url).pathname.endsWith("/store-secret"));
  expect(await sent?.json()).toEqual({ name: "Example", secret: "button-token", value: "pasted-value" });
  client.clear();
});

it("says why a pasted secret was not kept, in hz's own words, and keeps it to be mended", async () => {
  const said = "This is another value: the one asked for here begins with btn-";
  let answer: unknown = { status: 400, body: { error: said } };
  mockApi({
    "/api/system/connector/access": {
      name: "Example",
      title: "Example",
      status: {
        signed_in: true,
        grants: [],
        tool: "ready",
        secrets: [{ name: "button-token", title: "Token for buttons", hint: "", begins: "btn-", stored: false }],
      },
    },
    "/api/system/connector/store-secret": () => answer,
  });
  const { client } = setup();
  const user = userEvent.setup();
  await user.type(await screen.findByLabelText(/Token for buttons/), "usr-value");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(said);
  expect(screen.getByLabelText(/Token for buttons/)).toHaveValue("usr-value");
  answer = { status: 502, body: "" };
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Could not save it. Try again."));
  client.clear();
});
