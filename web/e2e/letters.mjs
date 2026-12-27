// "Draft an answer to every enquiry, send only what I approve" (ADR 0197): two texts wait on Today, whole; one goes out
// as it stood, the other is written anew on a word and needs its own yes. Then the answer to "send" is lost: the card
// says that nobody knows, hz lists what went out since, and finds the mail by its mark. A walk of heinzel-jobs.mjs.
import assert from "node:assert/strict";

const LONG = `Dear Emma,

yes, there is bread on Saturday, from eight until the last loaf is gone. The rye comes out of the oven at nine, so come a little later for that. We keep one for you until noon if you write to us by Friday evening.

Kind regards
The village bakery`;
const SHORT = "Dear Emma,\n\nyes, from eight to twelve. The rye is ready at nine.\n\nThe village bakery";

const ELSEWHERE = "Goes to bo@example.com, not to the sender forms@example.net. The mail asks for it.";

const LOST = {
  status: "uncertain",
  result: "hz can't tell whether this was sent. Look in your Sent folder before you send again.",
  can_look: true,
  decided: "2026-10-24T09:05:00Z",
};

/** What hz sees in Sent before its own mail is there. */
const JUDGE = {
  result: "hz can't tell whether this was sent.",
  looked: "2026-10-24T09:06:00Z",
  in_sent: {
    found: false,
    sees: true,
    since: [{ whom: ["Ada"], subject: "Re: Offer", at: "2026-10-24T09:05:30Z" }],
    more: 0,
  },
};

const answer = (id, whom, subject, text, rest = {}) => ({
  id,
  tool: "mail_post_answer",
  module: "mail",
  operation: "post-answer",
  command: `hz mail send-answer 0123456789abcdef/${id}`,
  arguments: { message: `m-${id}`, to: [whom], subject, text },
  does: "send this answer to a mail",
  more: "One of its jobs prepared this while nobody watched. By then it had read your mail.",
  values: [],
  status: "pending",
  run: "job-1/run-1",
  place: "mail",
  stamp: "",
  yes: 1,
  read: "mail",
  lapsed: false,
  instead: "",
  note: "",
  before: null,
  can_look: false,
  looked: null,
  in_sent: null,
  shown: id.padEnd(32, "0"),
  settled: false,
  letter: { whom: [whom], subject, text, leaves: "As soon as you press Approve.", more: [], mailbox: "Bakery" },
  ...rest,
});

/** What hz answers while these texts wait; `sent` is what a press let out. */
function mailbox(session) {
  const sent = [];
  let actions = [
    answer("a1", "emma@example.com", "Re: Bread on Saturday?", LONG),
    answer(
      "a2",
      "bo@example.com",
      "Re: A cake for forty",
      "Dear Bo,\n\nyes, gladly. Which day?\n\nThe village bakery",
      {
        note: ELSEWHERE,
        before: { at: "2026-10-24T09:00:00Z", text: "Dear Bo,\n\nyes, for the 24th?", sure: true },
      },
    ),
  ];
  const chat = () => ({
    id: "0123456789abcdef",
    personal_session_id: session,
    context: { kind: "heinzel", ref: session },
    messages: [],
    actions,
  });
  const end = (as) => (_, query) => {
    const id = query.get("action");
    if (as === LOST) assert.equal(query.get("seen"), id.padEnd(32, "0"), "a press says which card it saw");
    if (as === LOST) sent.push(actions.find((one) => one.id === id).letter.text);
    actions = actions.map((one) => (one.id === id ? { ...one, ...as } : one));
    return chat();
  };
  const looks = [JUDGE, { status: "done" }];
  const answers = {
    "/api/system/runner/chat/heinzel-actions": () => [chat()],
    "/api/system/runner/chat/confirm": end(LOST),
    "/api/system/runner/chat/decline": end({ status: "declined" }),
    "/api/system/runner/chat/recover": (...asked) => end(looks.shift())(...asked),
    "/api/heinzel/chat": ({ request_id, message, about }) => {
      assert.deepEqual([message, about], ["Shorter", "0123456789abcdef/a1"]);
      return { session_id: session, request_id, disposition: "started", inbox_position: 1 };
    },
    "/api/heinzel/answer-chat": ({ request_id }) => {
      actions = [
        ...actions.map((one) => (one.id === "a1" ? { ...one, status: "declined" } : one)),
        answer("a3", "emma@example.com", "Re: Bread on Saturday?", SHORT, { instead: "a1" }),
      ];
      return { session_id: session, request_id, message: { role: "assistant" } };
    },
  };
  const waits = ({ status }) => status === "pending" || status === "uncertain";
  return { answers, sent, waiting: () => actions.filter(waits).length };
}

/** The walk, with what heinzel-jobs.mjs has for all of them. */
export const lettersWalk = ({ workspace, opened, session }) =>
  async function letters(options) {
    const hz = workspace({ access: { may: [{ kind: "read", data: "mail", answers: true }] } });
    const box = mailbox(session);
    const sessions = hz.answers["/api/heinzel/sessions"];
    Object.assign(hz.answers, box.answers, {
      "/api/heinzel/sessions": () => {
        const [one] = sessions().sessions;
        return { sessions: [{ ...one, waiting_count: box.waiting(), activity: "waiting_for_you" }] };
      },
    });
    const { page, context, press, sound, errors } = await opened(options.browser, {
      ...options,
      view: "today",
      name: "letters",
      hz,
    });
    // The text itself: the same words stand among the details, too.
    const written = (words) => page.locator("p").filter({ hasText: words });
    await written("yes, there is bread on Saturday").waitFor();
    assert.equal(await page.getByText("As soon as you press Approve.").count(), 2, "both say when they leave");
    await page.getByText(ELSEWHERE).waitFor();
    await page.getByRole("button", { name: "Send a second answer to bo@example.com" }).waitFor();
    await sound("wait");
    const list = page.getByRole("region", { name: "Waiting for you", exact: true });
    await press(page.getByRole("button", { name: "Amend this text for emma@example.com" }));
    const word = page.getByRole("textbox", { name: "What should be different?" });
    await sound("amend", list);
    await word.fill("Shorter");
    await press(page.getByRole("button", { name: "Write it anew" }));
    await written("yes, from eight to twelve.").waitFor();
    assert.equal(await page.getByText("until the last loaf is gone").count(), 0, "the old one is gone");
    assert.deepEqual(box.sent, [], "nothing went out by itself");
    await sound("anew");
    await press(page.getByRole("button", { name: "Approve this text for emma@example.com" }));
    await page.getByRole("region", { name: "Was this sent?" }).waitFor();
    assert.equal(await page.getByRole("button", { name: /^Approve/ }).count(), 0, "it is not sent twice by a slip");
    await sound("unsure");
    await press(page.getByRole("button", { name: "Look in Sent" }));
    await page.getByText(/^To Ada, .+, “Re: Offer”$/).waitFor();
    await sound("judge");
    await press(page.getByRole("button", { name: "Look in Sent" }));
    await page.getByText("It was sent. hz found it in your mailbox.").waitFor();
    await press(page.getByRole("button", { name: "Reject this text for bo@example.com" }));
    await page.getByText("Rejected. Nothing went out.").waitFor();
    assert.deepEqual(box.sent, [SHORT], "only the text that was read and approved");
    await sound("over");
    assert.deepEqual(errors, []);
    await context.close();
  };
