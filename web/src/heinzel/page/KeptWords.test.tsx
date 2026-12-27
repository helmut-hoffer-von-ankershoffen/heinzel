// The words of texts that were sent or refused: how many hz has, how long it keeps them, and one press that clears them.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { proposal } from "@/test/chat";
import { renderPage } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { KeptWords } from "./KeptWords";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const letter = { whom: ["emma@example.com"], subject: "Re: Hi", text: "Dear Emma, yes.", leaves: "", more: [] };
const card = (id: string, status: string, more: object = {}) => ({ ...proposal, id, status, letter, ...more });

/** hz with these cards; `clear` is what it does when they are to be cleared. */
function hz(actions: object[], clear: (now: object[]) => object[] | Response = (now) => now) {
  let now = actions;
  const chats = () => [
    {
      id: "0123456789abcdef",
      personal_session_id: session,
      context: { kind: "heinzel", ref: session },
      actions: now,
      messages: [],
    },
  ];
  const api = mockApi({
    "/api/system/runner/chat/heinzel-actions": chats,
    "/api/system/runner/chat/clear-words": () => {
      const end = clear(now);
      if (end instanceof Response) return end;
      now = end;
      return chats();
    },
  });
  return { ...api, ...renderPage(<KeptWords sessionId={session} name="Anton" />) };
}
const cleared = (now: object[]) =>
  now.map((each) =>
    "status" in each && ["done", "declined"].includes(String(each.status))
      ? { ...each, letter: { ...letter, text: "" } }
      : each,
  );
const clears = (calls: Request[]) => calls.filter(({ url }) => url.includes("clear-words")).length;

it("counts what was decided, and clears it after a second press", async () => {
  const waiting = [card("a3", "pending"), card("a4", "uncertain"), card("a5", "running")];
  const { calls } = hz([card("a1", "done"), card("a2", "declined"), ...waiting], cleared);
  const user = userEvent.setup();
  const part = await screen.findByRole("region", { name: "Texts it wrote" });
  expect(part).toHaveTextContent("hz still has the words of 2 texts Anton wrote for you.");
  await expectAccessible(part);
  await user.click(within(part).getByRole("button", { name: "Clear the words now" }));
  const dialog = await screen.findByRole("alertdialog", { name: "Clear these words?" });
  expect(dialog).toHaveTextContent("For whom each text was, when, and about what stays.");
  expect(within(dialog).getByRole("button", { name: "Keep them" })).toHaveFocus();
  expect(clears(calls)).toBe(0);
  await user.click(within(dialog).getByRole("button", { name: "Clear the words now" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Cleared. What waits for you is still there.");
  expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole("button", { name: "Clear the words now" })).not.toBeInTheDocument());
  expect(screen.getByRole("heading", { name: "Texts it wrote" })).toHaveFocus();
  expect(clears(calls)).toBe(1);
});

it("keeps them when its person says so", async () => {
  const { calls } = hz([card("a1", "done")]);
  const user = userEvent.setup();
  const open = await screen.findByRole("button", { name: "Clear the words now" });
  await user.click(open);
  await user.click(await screen.findByRole("button", { name: "Keep them" }));
  expect(open).toHaveFocus();
  expect(clears(calls)).toBe(0);
});

it("says when hz could not, and they can be cleared again", async () => {
  hz([card("a1", "done")], () => new Response("{}", { status: 409 }));
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Clear the words now" }));
  await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Clear the words now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("hz could not clear them.");
  expect(screen.getByRole("button", { name: "Clear the words now" })).toBeInTheDocument();
});

it("is not there while there is nothing to clear", async () => {
  const { calls, container } = hz([card("a1", "pending"), { ...proposal, id: "a2", status: "done", letter: null }]);
  await waitFor(() => expect(calls.length).toBeGreaterThan(0));
  await waitFor(() => expect(container).toBeEmptyDOMElement());
});
