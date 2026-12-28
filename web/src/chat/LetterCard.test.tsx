// A text that waits for the person's yes: whole, for whom, and what Approve, Amend and Reject do.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { proposal } from "@/test/chat";
import { renderPage } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const text = `Dear Emma,\n\n${"yes, on Saturday. ".repeat(200)}\n\nYour bakery`;
const letter = {
  whom: ["emma@example.com"],
  subject: "Re: Saturday",
  text,
  leaves: "As soon as you press Approve.",
  more: [],
};
const answer = {
  ...proposal,
  id: "a1",
  module: "mail",
  operation: "post-answer",
  does: "send this answer to a mail",
  more: "One of its jobs prepared this while nobody watched.",
  arguments: { message: "m1", to: letter.whom, subject: letter.subject, text },
  values: [],
  letter,
};
const chat = (...actions: object[]) => ({
  id: "0123456789abcdef",
  personal_session_id: session,
  context: { kind: "heinzel", ref: session },
  actions,
  messages: [],
});
const path = (call: Request) => new URL(call.url).pathname;

/** hz with this one text; `anew` is what the Heinzel writes when it is asked to. */
function hz({ anew }: { anew?: string } = {}) {
  let actions: object[] = [answer];
  const end = (status: string) => () => {
    actions = [{ ...answer, status }];
    return chat(...actions);
  };
  const api = mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [chat(...actions)],
    "/api/system/runner/chat/confirm": end("done"),
    "/api/system/runner/chat/decline": end("declined"),
    "/api/heinzel/chat": async (call: Request) => {
      const { request_id } = (await call.clone().json()) as { request_id: string };
      return { session_id: session, request_id, disposition: "started", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": async (call: Request) => {
      const { request_id } = (await call.clone().json()) as { request_id: string };
      const written = { arguments: { ...answer.arguments, text: anew }, letter: { ...letter, text: anew } };
      const next = { ...answer, ...written, id: "a2", instead: "a1" };
      if (anew) actions = [{ ...answer, status: "declined" }, next];
      return { session_id: session, request_id, message: { role: "assistant" } };
    },
  });
  renderPage(<HeinzelActions sessionId={session} name="Anton" refresh="1" />);
  return api;
}
const card = () => screen.findByRole("region", { name: "Anton wants to send this answer to a mail." });

describe("a text that waits", () => {
  it("stands there whole, with for whom, about what and when it leaves", async () => {
    hz();
    const shown = await card();
    expect(within(shown).getByText(/^Dear Emma,/).textContent).toBe(text);
    const beside = (name: string) => within(shown).getByText(name).nextElementSibling;
    expect(beside("For")).toHaveTextContent("emma@example.com");
    expect(beside("About")).toHaveTextContent("Re: Saturday");
    expect(beside("Goes out")).toHaveTextContent("As soon as you press Approve.");
    await expectAccessible(shown);
  });

  it("says before the buttons that it goes to another address than the sender's", async () => {
    const note = "Goes to forms@example.net, not to the sender emma@example.com. The mail asks for it.";
    mockApi({ "/api/system/runner/chat/heinzel-actions": [chat({ ...answer, note })] });
    renderPage(<HeinzelActions sessionId={session} name="Anton" refresh="1" />);
    const line = await screen.findByText(note);
    const approve = screen.getByRole("button", { name: /^Approve/ });
    expect(line.compareDocumentPosition(approve)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("names the mailbox it leaves from", async () => {
    mockApi({
      "/api/system/runner/chat/heinzel-actions": [chat({ ...answer, letter: { ...letter, mailbox: "Bakery" } })],
    });
    renderPage(<HeinzelActions sessionId={session} name="Anton" refresh="1" />);
    expect((await screen.findByText("From")).nextElementSibling).toHaveTextContent("Bakery");
  });

  it.each([
    [{ text: "Dear Emma, no.", sure: true }, /^This mail got an answer already, on .*:$/],
    [{ text: "Dear Emma, no.", sure: false }, /^This mail may have an answer already, .* can’t tell/],
    [{ text: "", sure: true }, /^This mail got an answer already, .* does not have its text any more\.$/],
    [{ text: "", sure: false }, /^This mail may have an answer already, .* does not have its text any more\.$/],
  ])("says that the mail has an answer, and sends a second one only by its own press: %o", async (first, said) => {
    const before = { at: "2026-10-24T09:00:00Z", ...first };
    const { calls } = mockApi({
      "/api/system/runner/chat/heinzel-actions": [chat({ ...answer, before })],
      "/api/system/runner/chat/confirm": chat({ ...answer, status: "done" }),
    });
    renderPage(<HeinzelActions sessionId={session} name="Anton" refresh="1" />);
    expect(await screen.findByText(said)).toBeInTheDocument();
    if (first.text) expect(screen.getByText(first.text)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Approve/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Send a second answer to emma@example.com" }));
    await screen.findByRole("status");
    const [press] = calls.filter((call) => path(call).endsWith("/confirm"));
    expect(new URL(press?.url ?? "http://x").searchParams.get("again")).toBe("true");
  });

  it("goes out on Approve and not on Reject", async () => {
    const { calls } = hz();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Approve this text for emma@example.com" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Approved. It went to emma@example.com.");
    const pressed = calls.filter((call) => path(call).endsWith("/confirm"));
    expect(pressed.map((call) => new URL(call.url).searchParams.toString())).toEqual([
      "session=0123456789abcdef&action=a1",
    ]);
  });

  it.each([/^Approve/, /^Reject/])("takes the second click of a double-click for no answer: %o", async (name) => {
    const { calls } = hz();
    const button = await screen.findByRole("button", { name }); // the card before it went on the first click
    fireEvent.click(button, { detail: 2 });
    await userEvent.click(screen.getByRole("button", { name: /^Amend/ })); // the card is still there to be answered
    expect(await screen.findByRole("textbox", { name: "What should be different?" })).toHaveFocus();
    expect(calls.filter((call) => /confirm|decline/.test(path(call)))).toEqual([]);
  });

  it("stays here on Reject", async () => {
    const { calls } = hz();
    await userEvent.click(await screen.findByRole("button", { name: "Reject this text for emma@example.com" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Rejected. Nothing went out.");
    expect(calls.filter((call) => path(call).endsWith("/confirm"))).toEqual([]);
  });

  it("is written anew on a word, and the new text needs its own yes", async () => {
    const { calls } = hz({ anew: "Dear Emma, yes." });
    const otherWindow = new BroadcastChannel("hz.heinzel");
    const heard = new Promise((tell) => otherWindow.addEventListener("message", ({ data }) => tell(data)));
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Amend this text for emma@example.com" }));
    const field = screen.getByRole("textbox", { name: "What should be different?" });
    expect(field).toHaveFocus();
    expect(screen.queryByRole("button", { name: /^Approve/ })).not.toBeInTheDocument();
    await user.type(field, "Shorter{Enter}");
    expect(await screen.findByText("Dear Emma, yes.")).toBeInTheDocument();
    expect(screen.getByText("Written anew, as you said.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Anton wants to send this answer to a mail." })).toHaveFocus();
    expect(screen.queryByText(/on Saturday\. yes/)).not.toBeInTheDocument();
    const [said] = calls.filter((call) => path(call) === "/api/heinzel/chat");
    expect(await said?.clone().json()).toEqual({
      session_id: session,
      request_id: expect.any(String),
      message: "Shorter", // a stranger wrote the subject: it is never said as the person's own word
      about: "0123456789abcdef/a1",
      when_busy: "follow_up",
    });
    expect(calls.filter((call) => path(call).endsWith("/confirm"))).toEqual([]);
    expect(screen.getByRole("button", { name: /^Approve/ })).toBeEnabled();
    expect(await heard).toEqual({ ids: null }); // a word to it can change its look or its name, as in every talk
    otherWindow.close();
  });

  it("puts a text written anew where the one before it stood", async () => {
    const written = (id: string, text: string, rest: object = {}) => ({
      ...answer,
      id,
      letter: { ...letter, text },
      ...rest,
    });
    const actions = [
      written("a1", "first", { status: "declined" }),
      written("a2", "second"),
      written("a3", "first anew", { status: "declined", instead: "a1" }),
      written("a4", "first once more", { instead: "a3" }),
    ];
    mockApi({ "/api/system/runner/chat/heinzel-actions": [chat(...actions)] });
    renderPage(<HeinzelActions sessionId={session} name="Anton" refresh="1" />);
    const cards = await screen.findAllByRole("region", { name: /^Anton wants/ });
    expect(cards.map((each) => within(each).getByText(/^(first|second)/).textContent)).toEqual([
      "first once more",
      "second",
    ]);
  });

  it("says so when no new text came, and the old one waits as before", async () => {
    hz();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Amend/ }));
    await user.type(screen.getByRole("textbox"), "Shorter{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("There is no new text.");
    await waitFor(() => expect(screen.getByRole("button", { name: /^Approve/ })).toBeEnabled());
  });

  it("leaves the text alone when the person thinks again", async () => {
    const { calls } = hz();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Amend/ }));
    await user.type(screen.getByRole("textbox"), "Shorter");
    await user.click(screen.getByRole("button", { name: "Leave it as it is" }));
    expect(screen.getByRole("button", { name: /^Approve/ })).toBeEnabled();
    expect(calls.filter((call) => path(call) === "/api/heinzel/chat")).toEqual([]);
  });
});
