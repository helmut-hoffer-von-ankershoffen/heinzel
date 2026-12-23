import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { expectAccessible } from "@/test/render";
import { UnpairDevice } from "./UnpairDevice";

const calls: Request[] = [];
let holdings: Response;
let removal: () => Promise<Response>;

beforeEach(() => {
  calls.length = 0;
  removal = async () => Response.json({ revoked: ["ab12"] });
  localStorage.setItem("hz.device", "hzd_mine");
  sessionStorage.setItem("hz.token", "session");
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      calls.push(request);
      return request.method === "GET" ? holdings : removal();
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
  sessionStorage.clear();
});

it("asks first, naming the access tokens that go and those that may have been made here", async () => {
  holdings = Response.json({
    id: "ab12",
    tokens: [
      { id: "1", actor: "codex", scope: "read" },
      { id: "2", actor: "cursor", scope: "write" },
    ],
    unknown: [{ id: "3", actor: "old-agent", scope: "write" }],
  });
  const done = vi.fn();
  const { container } = render(<UnpairDevice onUnpaired={done} />);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Unpair" }));
  const question = await screen.findByRole("alertdialog", { name: "Unpair this browser?" });
  expect(question).toHaveTextContent("2 access tokens for agents were made on it and are revoked too");
  expect(question).toHaveTextContent("codex (read) and cursor (write)");
  expect(question).toHaveTextContent("1 access token stays, because nobody knows where it was made: old-agent (write)");
  await expectAccessible(container);
  expect(calls.map((request) => request.method)).toEqual(["GET"]);
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("alertdialog")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Unpair" }));
  await user.click(await screen.findByRole("button", { name: "Keep it" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(localStorage.getItem("hz.device")).toBe("hzd_mine");
  await user.click(screen.getByRole("button", { name: "Unpair" }));
  await user.click(await screen.findByRole("button", { name: "Unpair" }));
  await vi.waitFor(() => expect(done).toHaveBeenCalled());
  expect(calls.at(-1)?.method).toBe("DELETE");
  expect(sessionStorage.getItem("hz.token")).toBeNull();
});

it("says that nothing was removed and lets the person try again", async () => {
  holdings = Response.json({ id: "ab12", tokens: [], unknown: [] });
  const done = vi.fn();
  render(<UnpairDevice onUnpaired={done} />);
  const user = userEvent.setup();
  await user.click(screen.getByRole("button", { name: "Unpair" }));
  removal = async () => Response.json({ error: "Nothing was removed: the device can still get in." }, { status: 503 });
  await user.click(await screen.findByRole("button", { name: "Unpair" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Nothing was removed: the device can still get in.");
  removal = async () => Promise.reject(new TypeError("Failed to fetch"));
  await user.click(screen.getByRole("button", { name: "Unpair" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("this browser can probably still get in");
  expect(done).not.toHaveBeenCalled();
  expect(localStorage.getItem("hz.device")).toBe("hzd_mine");
  removal = async () => Response.json({ revoked: ["ab12"] });
  await user.click(screen.getByRole("button", { name: "Unpair" }));
  await vi.waitFor(() => expect(done).toHaveBeenCalled());
  expect(localStorage.getItem("hz.device")).toBeNull();
});

it("says that a sign-in shared through iCloud is more than this device", async () => {
  holdings = Response.json({ id: "ab12", shared: true, tokens: [], unknown: [] });
  render(<UnpairDevice onUnpaired={() => {}} />);
  await userEvent.setup().click(screen.getByRole("button", { name: "Unpair" }));
  expect(await screen.findByRole("alertdialog")).toHaveTextContent("every device that uses that sign-in goes with it");
});

it("says so when the host can't tell which tokens go with it", async () => {
  holdings = new Response(null, { status: 405 });
  render(<UnpairDevice onUnpaired={() => {}} />);
  await userEvent.setup().click(screen.getByRole("button", { name: "Unpair" }));
  expect(await screen.findByRole("alertdialog")).toHaveTextContent("Look under MCP.");
});
