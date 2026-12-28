import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import * as browser from "@/lib/browser";
import { expectAccessible, mockApi } from "@/test/render";
import { ConnectorAccounts } from "./ConnectorAccounts";
import { ConnectorSignIn } from "./ConnectorSignIn";
import { resetSignedIn } from "./signedIn";

const FIRST = { name: "Google", account: "", signed_in: true, first: true };
const FAMILY = { name: "Family", account: "family@example.com", signed_in: true, first: false };

const grant = (id: string) => {
  const [capability, mode] = id.split("-");
  return {
    grant: { id, title: id, explanation: "", default: mode === "read", capability, modes: [mode], scopes: [] },
    state: "unknown",
    needed: false,
  };
};
const KEY = {
  id: "key",
  title: "A key of its own",
  hint: "Needed when Google refuses this account.",
  url: "https://keys.example.invalid/new",
  file: true,
  secret: true,
  optional: true,
  value: "",
};
const access = (accounts: unknown[], more: object = {}) => ({
  name: "google",
  title: "Google",
  status: {
    signed_in: false,
    account: "",
    grants: ["calendar-read", "mail-read", "calendar-write", "mail-write"].map((id) => grant(id)),
    tool: "ready",
    install: "",
    problem: "",
    live: false,
  },
  asks: ["calendar-read", "mail-read"],
  remembered: false,
  computer: "made-up-computer",
  flow: null,
  accounts,
  fields: [],
  message: "",
  ...more,
});

function show(view = <ConnectorAccounts name="google" title="Google" />) {
  vi.spyOn(browser, "isLocalServer").mockReturnValue(true);
  sessionStorage.setItem("hz.token", "fictional-authority");
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return { ...render(<QueryClientProvider client={client}>{view}</QueryClientProvider>), user: userEvent.setup() };
}
const posted = (calls: Request[], path: string) =>
  Promise.all(calls.filter((call) => call.method === "POST" && call.url.endsWith(path)).map((call) => call.json()));

afterEach(() => {
  resetSignedIn();
  sessionStorage.clear();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("shows nothing for a connector that has one account only", async () => {
  const { calls } = mockApi({ "/api/system/connector/access": access([]) });
  const { container } = show();
  await waitFor(() => expect(calls).toHaveLength(1));
  expect(container).toBeEmptyDOMElement();
});

it("adds an account by its name and the sign-in on the vendor's page", async () => {
  let accounts: unknown[] = [FIRST];
  const flow = { id: "fictional-flow", state: "waiting", progress: { url: "https://example.invalid/consent" } };
  let state = "waiting";
  const { calls } = mockApi({
    "/api/system/connector/access": () => access(accounts),
    "/api/system/connector/connect": flow,
    "/api/system/connector/flow": () => ({ ...flow, state }),
    "/api/system/connector/open": () => {
      state = "succeeded";
      accounts = [FIRST, FAMILY];
      return { ...flow, state };
    },
  });
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Add another account" }));
  const name = screen.getByRole("textbox", { name: "What do you call this account?" });
  expect(name).toHaveFocus();
  await user.type(name, "google");
  expect(screen.getByRole("alert")).toHaveTextContent("You already have an account called Google.");
  expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  await user.clear(name);
  await user.type(name, " Family {Enter}");
  await user.click(await screen.findByRole("button", { name: "Read and change: sign in to Google" }));
  await user.click(await screen.findByRole("button", { name: "Open Google’s sign-in page" }));
  expect(await screen.findByText("Family is added.")).toBeVisible();
  expect(await screen.findByText("family@example.com")).toBeVisible();
  expect(await posted(calls, "/connect")).toEqual([
    {
      name: "google",
      wait: false,
      show: true,
      account: "Family",
      allow: ["calendar-read", "mail-read", "calendar-write", "mail-write"],
    },
  ]);
});

it("asks before it removes an account, and never offers to remove the first", async () => {
  let accounts = [FIRST, FAMILY];
  const { calls } = mockApi({
    "/api/system/connector/access": () => access(accounts),
    "/api/system/connector/disconnect": () => {
      accounts = [FIRST];
      return access(accounts, { message: "Family is removed." });
    },
  });
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Remove Family" }));
  expect(screen.queryByRole("button", { name: "Remove Google" })).not.toBeInTheDocument();
  await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Keep it" }));
  expect(await posted(calls, "/disconnect")).toEqual([]);
  await user.click(screen.getByRole("button", { name: "Remove Family" }));
  await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove Family" }));
  expect(await screen.findByText("Family is removed.")).toBeVisible();
  await waitFor(() => expect(screen.queryByText("family@example.com")).not.toBeInTheDocument());
  expect(await posted(calls, "/disconnect")).toEqual([{ name: "google", account: "Family" }]);
});

it("renames an account, and offers a sign-in that has ended again", async () => {
  const { calls } = mockApi({
    "/api/system/connector/access": access([FIRST, { ...FAMILY, signed_in: false }]),
    "/api/system/connector/rename": access([FIRST, FAMILY], { message: "Now called Home." }),
  });
  const { user, container } = show();
  await user.click(await screen.findByRole("button", { name: "Rename Family" }));
  const name = screen.getByRole("textbox", { name: "What do you call this account?" });
  await user.clear(name);
  await user.type(name, "Home");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Now called Home.")).toBeVisible();
  expect(await posted(calls, "/rename")).toEqual([{ name: "google", account: "Family", to: "Home" }]);
  await user.click(screen.getByRole("button", { name: "Sign in again" }));
  expect(await screen.findByRole("button", { name: "Read and change: sign in to Google" })).toBeEnabled();
  await expectAccessible(container);
});

it("takes a key of its own for an account the vendor refused, and keeps none of it", async () => {
  const { calls } = mockApi({
    "/api/system/connector/access": access([FIRST], { fields: [KEY] }),
    "/api/system/connector/enter": access([FIRST], { fields: [KEY], message: "Family has its own key now." }),
  });
  const { user } = show(<ConnectorSignIn name="google" title="Google" account="Family" />);
  await user.click(await screen.findByText("If Google refuses this account"));
  expect(screen.getByRole("link", { name: "Open the page for it" })).toHaveAttribute("href", KEY.url);
  const file = screen.getByLabelText("A key of its own");
  expect(screen.getByRole("button", { name: "Use it" })).toBeDisabled();
  await user.upload(file, new File(["x".repeat(20_000)], "movie.json", { type: "application/json" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("too large");
  await user.upload(file, new File(['{"installed": {}}'], "client_secret_1.json", { type: "application/json" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "Use it" })).toBeEnabled());
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Use it" }));
  expect(await screen.findByText("Family has its own key now.")).toBeVisible();
  expect(await posted(calls, "/enter")).toEqual([
    { name: "google", account: "Family", values: { key: '{"installed": {}}' } },
  ]);
  expect(screen.getByRole("button", { name: "Use it" })).toBeDisabled();
  expect(screen.getByRole("button", { name: "Read and change: sign in to Google" })).toBeEnabled();
});

it("signs in with what is typed where the vendor has no page, and says why it was refused", async () => {
  const fields = [
    { ...KEY, id: "address", title: "Address", hint: "", url: "", file: false, secret: false, optional: false },
    { ...KEY, id: "app-password", title: "App password", hint: "Not your usual one.", file: false, optional: false },
    { ...KEY, id: "server", title: "Server", hint: "", url: "", file: false, secret: false },
  ];
  let answer: unknown = { status: 400, body: { error: "The server refused the password." } };
  const { calls } = mockApi({
    "/api/system/connector/access": access([], { name: "imap", fields }),
    "/api/system/connector/enter": () => answer,
  });
  const done = vi.fn();
  const { user, container } = show(<ConnectorSignIn name="imap" title="Mailbox" onSignedIn={done} />);
  await user.type(await screen.findByRole("textbox", { name: "Address" }), "ada@example.com");
  const secret = screen.getByLabelText("App password");
  expect(secret).toHaveAttribute("type", "password");
  const submit = screen.getByRole("button", { name: "Sign in to Mailbox" });
  expect(submit).toBeDisabled();
  await user.type(secret, "abcd");
  await user.click(submit);
  expect(await screen.findByRole("alert")).toHaveTextContent("The server refused the password.");
  expect(secret).toHaveValue("");
  expect(screen.getByRole("textbox", { name: "Address" })).toHaveValue("ada@example.com");
  expect(done).not.toHaveBeenCalled();
  await expectAccessible(container);
  answer = access([], { name: "imap", fields, message: "Signed in." });
  await user.type(secret, "efgh");
  await user.click(submit);
  await waitFor(() => expect(done).toHaveBeenCalledOnce());
  expect(await posted(calls, "/enter")).toEqual([
    { name: "imap", values: { address: "ada@example.com", "app-password": "abcd", server: "" } },
    { name: "imap", values: { address: "ada@example.com", "app-password": "efgh", server: "" } },
  ]);
});

it("leaves the sign-in to each account when a connector has none of its own", async () => {
  const { calls } = mockApi({ "/api/system/connector/access": access([{ ...FAMILY, name: "Post" }]) });
  const { container } = show(<ConnectorSignIn name="imap" title="Mailbox" />);
  await waitFor(() => expect(calls).toHaveLength(1));
  await waitFor(() => expect(container).toBeEmptyDOMElement());
});

const LEFT =
  "Heinzel no longer reads Family, but could not delete its sign-in. Delete this folder: /made/up/state/google/3fa9c1.";

it("says that a sign-in is still on this computer when it could not be deleted", async () => {
  mockApi({
    "/api/system/connector/access": access([FIRST, FAMILY]),
    "/api/system/connector/disconnect": { status: 400, body: { error: LEFT } },
  });
  const { user } = show();
  await user.click(await screen.findByRole("button", { name: "Remove Family" }));
  await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove Family" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("could not delete its sign-in");
});

it("never says that an account is added again before anybody signed in", async () => {
  let accounts: unknown[] = [FIRST];
  const connects: number[] = [];
  mockApi({
    "/api/system/connector/access": () => access(accounts),
    "/api/system/connector/connect": () => {
      connects.push(connects.length + 1);
      accounts = [FIRST, FAMILY];
      return { id: `flow-${connects.length}`, state: "succeeded", progress: null };
    },
    "/api/system/connector/flow": () => ({ id: "flow-1", state: "succeeded", progress: null }),
    "/api/system/connector/disconnect": () => {
      accounts = [FIRST];
      return access(accounts, { message: "Family is removed." });
    },
  });
  const { user } = show();
  const name = async () => {
    await user.click(await screen.findByRole("button", { name: "Add another account" }));
    await user.type(screen.getByRole("textbox", { name: "What do you call this account?" }), "Family{Enter}");
  };
  await name();
  await user.click(await screen.findByRole("button", { name: "Read and change: sign in to Google" }));
  expect(await screen.findByText("Family is added.")).toBeVisible();
  // The wrong account was chosen on Google's page: remove it, and add it again under the same name.
  await user.click(await screen.findByRole("button", { name: "Remove Family" }));
  await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove Family" }));
  await screen.findByText("Family is removed.");
  await waitFor(() => expect(screen.queryByText("family@example.com")).not.toBeInTheDocument());
  await name();
  await new Promise((done) => setTimeout(done, 300));
  expect(connects).toEqual([1]);
  expect(screen.queryByText("Family is added.")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Read and change: sign in to Google" })).toBeVisible();
});

it("asks for a pasted secret of the connector's own only, never in the row of another account", async () => {
  const own = access([FIRST, FAMILY]);
  const secrets = [{ name: "button-token", title: "Token for buttons", hint: "", begins: "", stored: false }];
  mockApi({ "/api/system/connector/access": { ...own, status: { ...own.status, secrets } } });
  const { unmount } = show(<ConnectorSignIn name="google" title="Google" />);
  expect(await screen.findByLabelText(/Token for buttons/)).toBeVisible();
  unmount();
  show(<ConnectorSignIn name="google" title="Google" account="Family" />);
  // This button is there once hz has said how the account stands, and so what is asked for.
  expect(await screen.findByRole("button", { name: "Read and change: sign in to Google" })).toBeVisible();
  expect(screen.queryByLabelText(/Token for buttons/)).toBeNull();
});
