// A press of which nobody knows whether it did its work: hz says so, looks where it can, and repeats nothing by itself.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { proposal } from "@/test/chat";
import { renderPage } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const CANT_TELL = "hz can't tell whether this was sent. Look in your Sent folder before you send again.";
const letter = { whom: ["emma@example.com"], subject: "Re: Hi", text: "Dear Emma, yes.", leaves: "", more: [] };
const SEEN = "0123456789abcdef0123456789abcdef";
const pending = { ...proposal, id: "a1", module: "mail", operation: "post-answer", values: [], letter, shown: SEEN };
const lost = { ...pending, status: "uncertain", result: CANT_TELL, can_look: true, decided: "2026-10-24T09:05:00Z" };
const tool = {
  ...proposal,
  status: "uncertain",
  does: "use “reserve book” of the connected server “Library”",
  result: "hz can't tell whether this was done. Look there before you do it again.",
};
const chat = (...actions: object[]) => ({
  id: "0123456789abcdef",
  personal_session_id: session,
  context: { kind: "heinzel", ref: session },
  actions,
  messages: [],
});

/** hz with this one card; `ends` is how it stands after each kind of press. */
function hz(card: object, ends: Partial<Record<"confirm" | "recover" | "decline", object | Response>> = {}) {
  let now = card;
  const press = (what: keyof typeof ends) => () => {
    const end = ends[what];
    if (end instanceof Response) return end;
    now = { ...now, ...end };
    return chat(now);
  };
  const api = mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [chat(now)],
    "/api/system/runner/chat/confirm": press("confirm"),
    "/api/system/runner/chat/recover": press("recover"),
    "/api/system/runner/chat/decline": press("decline"),
  });
  renderPage(<HeinzelActions sessionId={session} name="Anton" refresh="1" />);
  return api;
}
const pressed = (calls: Request[]) =>
  calls
    .map((call) => new URL(call.url))
    .filter((url) => /confirm|recover|decline/.test(url.pathname))
    .map((url) => `${url.pathname.split("/").at(-1)}${url.searchParams.get("again") === "true" ? " again" : ""}`);

describe("a press whose answer was lost", () => {
  it("turns the card into one that says so, and looks before it sends again", async () => {
    const { calls } = hz(pending, { confirm: lost, recover: { status: "done", result: "" } });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: /^Approve/ }));
    const card = await screen.findByRole("region", { name: "Was this sent?" });
    expect(card).toHaveTextContent(CANT_TELL);
    expect(card).toHaveTextContent("emma@example.com");
    expect(within(card).getByRole("heading")).toHaveFocus();
    expect(screen.queryByRole("button", { name: /^Approve/ })).not.toBeInTheDocument();
    await expectAccessible(card);
    // A card that has just come takes no press for a moment (`useSteadyCards`), however fast this machine is.
    const read = performance.now() + 600;
    vi.spyOn(performance, "now").mockReturnValue(read);
    await user.click(within(card).getByRole("button", { name: "Look in Sent" }));
    vi.restoreAllMocks();
    expect(await screen.findByRole("status")).toHaveTextContent("It was sent. hz found it in your mailbox.");
    await waitFor(() => expect(screen.queryByRole("region", { name: "Was this sent?" })).not.toBeInTheDocument());
    expect(pressed(calls)).toEqual(["confirm", "recover"]);
  });

  it.each(["Send again anyway", "Leave it"])(
    "takes the second click of a double-click for no answer: %s",
    async (name) => {
      const { calls } = hz(lost, { recover: { status: "done", result: "" } });
      const button = await screen.findByRole("button", { name }); // the first one was Approve, and its answer got lost
      fireEvent.click(button, { detail: 2 });
      await userEvent.click(screen.getByRole("button", { name: "Look in Sent" }));
      expect(await screen.findByRole("status")).toHaveTextContent("It was sent.");
      expect(pressed(calls)).toEqual(["recover"]);
    },
  );

  it("lists what went out since the press, and sends again only by a press of its own", async () => {
    const since = [{ whom: ["Ada", "bo@example.com"], subject: "Re: Offer", at: "2026-10-24T09:07:00Z" }];
    const { calls } = hz(lost, {
      recover: { looked: "2026-10-24T09:10:00Z", in_sent: { found: false, sees: true, since, more: 2 } },
      confirm: { status: "done", result: "" },
    });
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Look in Sent" }));
    expect(await screen.findByText(/This went out around your press and after it:$/)).toBeInTheDocument();
    const card = screen.getByRole("region", { name: "Was this sent?" });
    expect(within(card).getByRole("listitem")).toHaveTextContent(/^To Ada, bo@example\.com, .+, “Re: Offer”$/);
    expect(card).toHaveTextContent("And 2 more.");
    await user.click(screen.getByRole("button", { name: "Send again anyway" }));
    expect(await screen.findByText("Approved. It went to emma@example.com.")).toBeInTheDocument();
    expect(pressed(calls)).toEqual(["recover", "confirm again"]);
  });

  it.each([
    [{ sees: true, since: [], more: 0 }, /Nothing went out around your press or after it\./],
    [{ sees: false, since: [], more: 0 }, /your mailbox does not tell it which mails were sent\./],
  ])("tells an empty folder from one hz can not judge", async (found, says) => {
    hz({ ...lost, looked: "2026-10-24T09:10:00Z", in_sent: { found: false, ...found } });
    expect(await screen.findByText(says)).toBeInTheDocument();
  });

  it("shows before a second press all that the first card said: the text, where it goes, and another answer", async () => {
    const note = "Goes to forms@example.net, not to the sender emma@example.com. The mail asks for it.";
    const before = { at: "2026-10-24T09:20:00Z", text: "Dear Emma, no.", sure: true };
    hz({ ...lost, note, before });
    await screen.findByRole("button", { name: "Send again anyway" });
    for (const words of [note, "Dear Emma, yes.", "Dear Emma, no."]) expect(screen.getByText(words)).toBeVisible();
  });

  it("says in hz's own words why a press did nothing, and brings back the card as it saw it", async () => {
    const reason = "This card changed since you saw it, so nothing was done. Look at it again";
    const { calls } = hz(pending, { confirm: Response.json({ error: reason }, { status: 400 }) });
    await userEvent.click(await screen.findByRole("button", { name: /^Approve/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(reason);
    const press = calls.map((call) => new URL(call.url)).find((url) => url.pathname.endsWith("/confirm"));
    expect(press?.searchParams.get("seen")).toBe(SEEN);
    await waitFor(() => expect(calls.filter((call) => call.url.includes("heinzel-actions"))).toHaveLength(2));
  });

  it("claims no failure when hz did not answer", async () => {
    hz(pending, { confirm: new Response("", { status: 502 }) });
    await userEvent.click(await screen.findByRole("button", { name: /^Approve/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("hz did not hear how that ended.");
  });

  it.each([
    [Response.json({ error: "Bakery could not be read now" }, { status: 400 }), "Bakery could not be read now"],
    [new Response("", { status: 502 }), "hz could not look in your mailbox."],
  ])("says so when hz can not look, and keeps the card", async (recover, says) => {
    hz(lost, { recover });
    await userEvent.click(await screen.findByRole("button", { name: "Look in Sent" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(says);
    expect(screen.getByRole("region", { name: "Was this sent?" })).toBeInTheDocument();
  });

  it("goes when it is left, and nothing is sent", async () => {
    const { calls } = hz(lost, { decline: { settled: true } });
    await userEvent.click(await screen.findByRole("button", { name: "Leave it" }));
    expect(await screen.findByRole("status")).toHaveTextContent("All right. hz does nothing more about it.");
    await waitFor(() => expect(screen.queryByRole("region", { name: "Was this sent?" })).not.toBeInTheDocument());
    expect(pressed(calls)).toEqual(["decline"]);
  });

  it("offers no look where hz can not look, and has the same words for every tool", async () => {
    const { calls } = hz(tool, { confirm: { status: "done", result: "" } });
    const card = await screen.findByRole("region", { name: "Was this done?" });
    expect(card).toHaveTextContent("hz can't tell whether this was done. Look there before you do it again.");
    expect(card).toHaveTextContent("use “reserve book” of the connected server “Library”");
    expect(within(card).queryByRole("button", { name: "Look in Sent" })).not.toBeInTheDocument();
    await userEvent.click(within(card).getByRole("button", { name: "Do it again anyway" }));
    await screen.findByRole("status");
    expect(pressed(calls)).toEqual(["confirm again"]);
  });

  it("says that a press from somewhere else is under way, without a button", async () => {
    hz({ ...pending, status: "running" });
    expect(await screen.findByRole("status")).toHaveTextContent("hz is sending this to emma@example.com now.");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
