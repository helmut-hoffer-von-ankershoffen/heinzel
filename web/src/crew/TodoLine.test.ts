import { describe, expect, it } from "vitest";
import { inOrder, type TodoItem } from "@/heinzel/todo/useTodo";
import { lineOf } from "./TodoLine";

const item = (what: string, state: string): TodoItem => ({
  what,
  state,
  why: "",
  waits_for: null,
  waits_on: "",
  since: null,
  said: false,
});

describe("the line of the checklist", () => {
  it("says how far it is and what it is doing, else what comes next", () => {
    const list = [item("Rooms", "done"), item("Tape", "open"), item("Books", "doing")];
    expect(lineOf(list)).toBe("1 of 3 done: Books");
    expect(lineOf(list.slice(0, 2))).toBe("1 of 2 done: Tape");
    expect(lineOf(list.slice(0, 1))).toBe("1 of 1 done");
  });
  it("puts what waits for the person before all else", () => {
    const list = [item("Books", "doing"), item("Choose the day", "waiting")];
    expect(lineOf(list)).toBe("Waiting for you: Choose the day");
    expect(inOrder(list).map(({ what }) => what)).toEqual(["Choose the day", "Books"]);
  });
  it("takes a state it doesn't know for one that is open", () => {
    expect(lineOf([item("Tape", "resting")])).toBe("0 of 1 done: Tape");
  });
});
