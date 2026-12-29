// The question whether a Heinzel may read a kind of your data (ADR 0193): hz's words, no answer preselected, and only a
// press answers it.
import { render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { SchemaDataRights, SchemaJobSource } from "@/api/client";
import { useDataRights } from "@/api/queries";
import { Providers, queryClient } from "@/app/providers";
import { dataRights } from "@/test/dataRights";
import { posted, sessionId } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { DataQuestions, TurnClosedQuestions } from "./DataQuestions";

const items = { id: `data-${"a".repeat(32)}`, kind: "work-items" as const };
const mail = { id: `data-${"b".repeat(32)}`, kind: "mail" as const };
const WORDS = "Yes, you may read my work items this time.";

function show(rights: Partial<SchemaDataRights>, answers: Record<string, unknown> = {}, busy = false) {
  sessionStorage.setItem("hz.token", "test-token");
  const { calls } = mockApi({ ...dataRights(sessionId, rights), ...answers });
  const onGoOn = vi.fn();
  const view = (busyNow: boolean) => (
    <Providers client={client}>
      <DataQuestions sessionId={sessionId} name="Pip" newest="1" busy={busyNow} onGoOn={onGoOn} />
    </Providers>
  );
  const client = queryClient();
  const { rerender, ...rest } = render(view(busy));
  return { calls, onGoOn, become: (busyNow: boolean) => rerender(view(busyNow)), ...rest };
}

describe("the question", () => {
  it.each([
    ["work-items", "work items", "It then sees their titles, how they stand and who works on them. The text goes to"],
    ["mail", "mail", "It then sees who writes to you and what. The text goes to"],
    ["calendar", "calendar", "It then sees your meetings: when, where, about what and with whom. The text goes to"],
    ["documents", "documents", "It then sees the text of the documents you can open. It goes to"],
  ] as const)("about %s says in plain words what it sees and which AI gets it", async (kind, named, sees) => {
    const { container } = show({ questions: [{ ...items, kind }] });
    const card = await screen.findByRole("region", { name: `Pip wants to read your ${named}.` });
    expect(card).toHaveAccessibleDescription(`${sees} Claude Code, its AI.`);
    expect(card).toHaveTextContent("For an hour: only reading, only in this chat.");
    expect(card).toHaveTextContent(
      "Always also covers its scheduled work. Once it has read there, it uses nothing that could pass your data on, such as web pages. You can take Always back inside Pip, under Customize.",
    );
    expect(card).not.toHaveTextContent(items.id);
    await expectAccessible(container);
  });

  const mailbox = { data: "mail", provider: "google", beside: [], accounts: [], others: [], problem: "", partly: "" };
  const OUT = "You are not signed in to Family. Sign in there in Settings.";
  it.each([
    ["accounts", { accounts: ["Work", "Family"], partly: OUT }, "Reads your mail: Work and Family", OUT],
    ["connectors", { beside: ["imap"] }, "Reads your mail: Google and Mailbox", ""],
    [
      "one connector while another is gone",
      { partly: "Imap can't be reached." },
      "Reads your mail: Google",
      "Imap can't",
    ],
    ["accounts that all are signed out", { accounts: ["Work", "Family"], problem: OUT }, "Work and Family", OUT],
  ])("names all %s a yes covers, and what can't be read", async (_, more, reads, wrong) => {
    const { container } = show({ questions: [{ ...mail, source: { ...mailbox, ...more } as SchemaJobSource }] });
    const card = await screen.findByRole("region", { name: "Pip wants to read your mail." });
    expect(card).toHaveTextContent(reads);
    if (wrong) expect(card).toHaveTextContent(wrong);
    else expect(card).not.toHaveTextContent("Settings");
    expect(card).toHaveAccessibleDescription(expect.stringContaining(reads));
    await expectAccessible(container);
  });

  it("says no more than before when there is one account", async () => {
    show({ questions: [{ ...mail, source: { ...mailbox, others: ["imap"] } as SchemaJobSource }] });
    const card = await screen.findByRole("region", { name: "Pip wants to read your mail." });
    expect(card).not.toHaveTextContent("Google");
  });

  it("names no AI when hz can't tell which one", async () => {
    show({ questions: [items], ai: null });
    expect(await screen.findByText(/The text goes to the AI it uses\.$/)).toBeInTheDocument();
  });

  it("has three equal answers and none of them chosen, focused or pressed by a key elsewhere", async () => {
    const { calls } = show({ questions: [items] });
    const buttons = within(await screen.findByRole("list")).getAllByRole("button");
    expect(buttons.map((one) => one.textContent)).toEqual(["For an hour", "Always", "No"]);
    expect(new Set(buttons.map((one) => one.className)).size).toBe(1);
    for (const one of buttons) expect(one).not.toHaveFocus();
    await userEvent.setup().keyboard("{Enter}");
    expect(posted(calls, "/answer-data-question")).toEqual([]);
  });

  it.each([
    ["Always", "always"],
    ["For an hour", "hour"],
    ["No", "no"],
  ])("takes %s from the keyboard, once, and goes on with hz's words", async (label, answer) => {
    const user = userEvent.setup();
    const { calls, onGoOn } = show(
      { questions: [items] },
      { "/api/heinzel/answer-data-question": () => ({ request_id: "data-answer-1", message: WORDS }) },
    );
    (await screen.findByRole("button", { name: label })).focus();
    await user.keyboard("{Enter}{Enter}");
    await waitFor(() => expect(onGoOn).toHaveBeenCalledWith({ request_id: "data-answer-1", message: WORDS }));
    const [press, ...more] = posted(calls, "/answer-data-question");
    expect(more).toEqual([]);
    expect(await press?.json()).toEqual({ session_id: sessionId, question: items.id, answer });
    expect(screen.getByRole("region", { name: "Pip asks you" })).toHaveFocus();
  });

  it("waits for the last question of an answer before it goes on", async () => {
    const user = userEvent.setup();
    let open = [items, mail] as SchemaDataRights["questions"];
    const { onGoOn } = show(
      {},
      {
        "/api/heinzel/data-rights": () => ({
          session_id: sessionId,
          ai: null,
          allowed: [],
          questions: open,
          missed: [],
        }),
        "/api/heinzel/answer-data-question": () => {
          open = open.slice(1);
          return open.length ? { request_id: null, message: null } : { request_id: "data-answer-1", message: WORDS };
        },
      },
    );
    const first = await screen.findByRole("region", { name: "Pip wants to read your work items." });
    await user.click(within(first).getByRole("button", { name: "For an hour" }));
    await waitFor(() => expect(first).not.toBeInTheDocument());
    expect(onGoOn).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "No" }));
    await waitFor(() => expect(onGoOn).toHaveBeenCalledTimes(1));
  });

  it("goes nowhere when the press was refused, and stays to be answered", async () => {
    const { onGoOn } = show(
      { questions: [items] },
      { "/api/heinzel/answer-data-question": () => ({ status: 400, body: { error: "That question is closed" } }) },
    );
    await userEvent.setup().click(await screen.findByRole("button", { name: "Always" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Your answer did not go through. Try again.");
    expect(screen.getByRole("button", { name: "Always" })).toBeInTheDocument();
    expect(onGoOn).not.toHaveBeenCalled();
  });

  it("is not there while its Heinzel answers, or when nothing is asked", async () => {
    const { become } = show({ questions: [items] }, {}, true);
    await waitFor(() => expect(screen.queryByRole("button", { name: "Always" })).not.toBeInTheDocument());
    become(false);
    expect(await screen.findByRole("button", { name: "Always" })).toBeInTheDocument();
    become(true);
    expect(screen.queryByRole("button", { name: "Always" })).not.toBeInTheDocument();
  });

  it("shows no question of another Heinzel", async () => {
    show({ session_id: "hz-ZZZZZZZZZZZZZZZZZZZZZZZZZZ", questions: [items] });
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load what your Heinzel asks you.");
    expect(screen.queryByRole("button", { name: "Always" })).not.toBeInTheDocument();
  });
});

describe("a question left by writing something else", () => {
  it("says so in one line and takes no press", async () => {
    const { container } = render(<TurnClosedQuestions closed={[{ ...items, turn_id: "turn-1" }]} name="Pip" />);
    expect(screen.getByText(/^Pip asked to read your work items\./)).toHaveTextContent(
      "Closed because the chat went on: nothing was done or shared. Ask again to get the question back.",
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    await expectAccessible(container);
  });

  it("stays known while the chat reads again for a newer message, and no question does", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    const closed = [{ ...items, turn_id: "turn-1" }];
    mockApi(dataRights(sessionId, { closed, questions: [mail] }));
    const client = queryClient();
    const { result, rerender } = renderHook(({ newest }) => useDataRights(sessionId, newest), {
      initialProps: { newest: "1" },
      wrapper: ({ children }) => <Providers client={client}>{children}</Providers>,
    });
    await waitFor(() => expect(result.current.data?.questions).toEqual([mail]));
    rerender({ newest: "2" });
    expect([result.current.data?.closed, result.current.data?.questions]).toEqual([closed, []]);
    await waitFor(() => expect(result.current.data?.questions).toEqual([mail]));
  });
});
