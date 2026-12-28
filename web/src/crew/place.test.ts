import { describe, expect, it } from "vitest";
import { placed, type Row, withoutQuotes } from "./place";
import type { Address, CrewMessage, Reached } from "./types";

const HELMI = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const NELE = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const here = (heinzel: string, name: string): Address => ({ heinzel, name, workspace: "", workspace_name: "" });
const helmi = here(HELMI, "Helmi");
const nele = here(NELE, "Nele");
const at = (minute: number, second = 0) => new Date(Date.UTC(2026, 11, 26, 10, minute, second)).toISOString();

const message = (id: string, by: Address, to: Address, when: string, read: Partial<Reached> = {}): CrewMessage => ({
  message_id: id,
  kind: "message",
  by,
  to: [to],
  text: id,
  at: when,
  answers: null,
  answer_in: "",
  waits: false,
  written_in: "",
  chain: { chain_id: "c", step: 1, own_word: true, outside: false },
  reached: [{ to, state: "read", at: when, why: "", over: false, ...read }],
});
const row = (role: string, when: string, run?: string, outcome = "done"): Row => ({
  role,
  text: "",
  at: when,
  job_run: run ? { job_id: run, outcome } : null,
});
const all = { older: false, newer: false, stays: () => false };
const ids = (messages: CrewMessage[] | undefined) => messages?.map(({ message_id }) => message_id);

describe("where a message between Heinzels stands", () => {
  it("puts what was asked and answered in a turn between the question and its answer", () => {
    const rows = [row("user", at(0)), row("assistant", at(1))];
    const found = placed(
      [message("asks", helmi, nele, at(0, 10)), message("says", nele, helmi, at(0, 20))],
      rows,
      HELMI,
      all,
    );
    expect(ids(found.before.get(1))).toEqual(["asks", "says"]);
    expect(found.end).toEqual([]);
  });

  it("takes the place of hz's own line about a turn that others began", () => {
    const rows = [row("user", at(5), "messages"), row("assistant", at(6), "messages")];
    const came = message("came", helmi, nele, at(4), { at: at(5) });
    const found = placed([came, message("answer", nele, helmi, at(5, 30))], rows, NELE, all);
    expect([...found.covered]).toEqual([0]);
    expect(ids(found.before.get(1))).toEqual(["came", "answer"]);
  });

  // As hz 26 December wrote it: when the turn is over, "read" moves to its end, just after the report.
  it("puts what a finished turn has read above its answer and its report, not below them", () => {
    const rows = [row("user", at(5), "messages"), row("assistant", at(5, 30), "messages"), row("user", at(8))];
    const came = message("came", helmi, nele, at(4), { at: at(5, 31), over: true });
    const answer = { ...message("answer", nele, helmi, at(5, 20)), answers: "came" };
    const found = placed([came, answer], rows, NELE, all);
    expect([...found.covered]).toEqual([0]);
    expect(ids(found.before.get(1))).toEqual(["came", "answer"]);
    expect(found.end).toEqual([]);
  });

  it("takes the place of hz's line when something it began has ended", () => {
    const rows = [
      row("user", at(1)),
      row("assistant", at(2)),
      row("user", at(5, 1), "messages"),
      row("assistant", at(6), "messages"),
    ];
    const ended: CrewMessage = {
      ...message("ended", helmi, helmi, at(5), { at: at(6, 1), over: true }),
      kind: "ended",
    };
    const found = placed([ended], rows, HELMI, all);
    expect([...found.covered]).toEqual([2]);
    expect(ids(found.before.get(3))).toEqual(["ended"]);
  });

  it("leaves what a stopped answer had read with its own question", () => {
    const rows = [row("user", at(1)), row("assistant", at(2)), row("user", at(5))];
    const came = message("came", nele, helmi, at(5, 10), { at: at(5, 20), over: true });
    expect(ids(placed([came], rows, HELMI, all).end)).toEqual(["came"]);
  });

  it("puts what is read just now below the last row, and in place of hz's line", () => {
    const came = message("came", helmi, nele, at(4), { at: at(5, 1), over: false });
    const found = placed([came], [row("user", at(5), "messages")], NELE, all);
    expect([...found.covered]).toEqual([0]);
    expect(ids(found.end)).toEqual(["came"]);
  });

  it("keeps an answer below its question when the other Mac's clock is ahead", () => {
    const rows = [row("user", at(5), "messages"), row("assistant", at(6), "messages")];
    const came = message("came", { ...helmi, workspace: "ws-1" }, nele, at(9), { at: at(6, 1), over: true });
    const answer = { ...message("answer", nele, helmi, at(5, 30)), answers: "came" };
    expect(ids(placed([came, answer], rows, NELE, all).before.get(1))).toEqual(["came", "answer"]);
  });

  it("leaves that line where it says why nothing came of it, and where it is a job's", () => {
    const rows = [row("user", at(5), "messages", "failed"), row("user", at(8), "job-day")];
    const came = [message("came", helmi, nele, at(4)), message("later", helmi, nele, at(7))];
    const found = placed(came, rows, NELE, { ...all, stays: (index) => index === 0 });
    expect(found.covered.size).toBe(0);
    expect(ids(found.before.get(0))).toEqual(["came"]);
    expect(ids(found.before.get(1))).toEqual(["later"]);
  });

  it("goes by the moment it was read here, not by another Mac's clock", () => {
    const rows = [row("user", at(0)), row("assistant", at(1)), row("user", at(5), "messages")];
    const found = placed(
      [message("came", { ...helmi, workspace: "ws-1" }, nele, at(0, 30), { at: at(5) })],
      rows,
      NELE,
      all,
    );
    expect(ids(found.end)).toEqual(["came"]);
  });

  it("keeps what is not read yet at the end, and leaves out what belongs to a page that isn't shown", () => {
    const rows = [row("user", at(3)), row("assistant", at(4))];
    const waits = message("waits", helmi, nele, at(1), { state: "arrived" });
    const old = message("old", nele, helmi, at(1));
    const fresh = message("fresh", nele, helmi, at(9));
    const found = placed([waits, old, fresh], rows, NELE, { ...all, older: true, newer: true });
    expect(found).toEqual({ before: new Map(), end: [], waiting: [], covered: new Set() });
    expect(ids(placed([waits, old, fresh], rows, NELE, all).waiting)).toEqual(["waits"]);
  });
});

describe("the report without the messages it repeats", () => {
  const report =
    "> **Helmi → Nele**\n> How are you?\n> \n> Really?\n\n> **Nele → Helmi**\n> Fine.\n\n> A saying.\n\nAll is well.";
  it("drops as many quotes as stand above it", () => {
    expect(withoutQuotes(report, 2)).toBe("> A saying.\n\nAll is well.");
    expect(withoutQuotes(report, 0)).toBe(report);
  });
  it("never leaves nothing", () => {
    expect(withoutQuotes("> Only this", 1)).toBe("> Only this");
    expect(withoutQuotes("No quote", 3)).toBe("No quote");
  });
});
