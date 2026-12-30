import { act, cleanup, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { authorityEpoch, dropSessionToken } from "@/api/token";
import { reloadHeld } from "@/features/runtime/updates/work";
import { keptMessages, otherWindow } from "@/test/keptMessage";
import { ownComputer } from "@/test/ownComputer";
import { useDurableDraft } from "./durableDraft";

beforeEach(ownComputer);
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  sessionStorage.clear();
  localStorage.clear();
});

it("holds the reload after an automatic update while the durable composer has unsent work", () => {
  const hook = renderHook(() => useDurableDraft("session-1"));
  expect(reloadHeld()).toBe(false);
  act(() => {
    hook.result.current.update({ text: "Not sent yet" });
  });
  expect(reloadHeld()).toBe(true);
  act(() => {
    hook.result.current.update({ text: "" });
  });
  expect(reloadHeld()).toBe(false); // an empty composer releases it
  hook.unmount();
  expect(reloadHeld()).toBe(false);
});

it("lets text the person can no longer edit go, while a message on its way still holds the reload", () => {
  const hook = renderHook(() => useDurableDraft("session-2"));
  act(() => {
    hook.result.current.update({ text: "Left behind" });
  });
  expect(reloadHeld()).toBe(true);
  act(() => hook.result.current.setLocked(true)); // retired, or the chat didn't load
  expect(reloadHeld()).toBe(false);
  expect(hook.result.current.state.text).toBe("Left behind"); // kept: the update preparation saves it
  act(() => {
    hook.result.current.update({ pending: { request_id: "r-1", message: "On its way" } });
  });
  expect(reloadHeld()).toBe(true);
  act(() => hook.result.current.setLocked(false));
  act(() => {
    hook.result.current.update({ pending: null });
  });
  expect(reloadHeld()).toBe(true); // editable again: the text holds
  hook.unmount();
});

const KEPT = "hz.durable.composer.session-keep";

it("keeps an unsent message on disk for a day, so a quit of the app does not lose it", () => {
  const first = renderHook(() => useDurableDraft("session-keep"));
  act(() => {
    first.result.current.update({ text: "Not sent yet" });
  });
  expect(localStorage.getItem(KEPT)).toContain("Not sent yet");
  first.unmount();
  expect(renderHook(() => useDurableDraft("session-keep")).result.current.state.text).toBe("Not sent yet");

  const old = JSON.parse(localStorage.getItem(KEPT) as string);
  localStorage.setItem(KEPT, JSON.stringify({ ...old, saved_at: Date.now() - 25 * 3_600_000 }));
  expect(renderHook(() => useDurableDraft("session-keep")).result.current.state.text).toBe("");
  expect(localStorage.getItem(KEPT)).toBeNull();
});

it("removes the kept message when the draft is emptied", () => {
  const hook = renderHook(() => useDurableDraft("session-keep"));
  act(() => {
    hook.result.current.update({ text: "Gone soon" });
  });
  act(() => {
    hook.result.current.update({ text: "" });
  });
  expect(localStorage.getItem(KEPT)).toBeNull();
});

it("removes every kept message when the person signs out", () => {
  const hook = renderHook(() => useDurableDraft("session-keep"));
  sessionStorage.setItem("hz.token", "session");
  act(() => {
    hook.result.current.update({ text: "Private" });
  });
  expect(localStorage.getItem(KEPT)).toContain("Private");
  dropSessionToken();
  expect(localStorage.getItem(KEPT)).toBeNull();
});

it("keeps the messages while the browser stays paired after its link session ends", () => {
  const hook = renderHook(() => useDurableDraft("session-keep"));
  localStorage.setItem("hz.device", "hzd_mine");
  act(() => {
    hook.result.current.update({ text: "Still here" });
  });
  dropSessionToken();
  expect(localStorage.getItem(KEPT)).toContain("Still here");
});

it("shows the newer text another window of the same chat saved", () => {
  const hook = renderHook(() => useDurableDraft("session-keep"));
  act(() => {
    hook.result.current.update({ text: "Older" });
  });
  const newer = JSON.stringify({
    ...JSON.parse(localStorage.getItem(KEPT) as string),
    text: "Newer from the other window",
  });
  localStorage.setItem(KEPT, newer);
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: KEPT, newValue: newer, storageArea: localStorage }));
  });
  expect(hook.result.current.state.text).toBe("Newer from the other window");
});

const OLD_KEY = "hz.durable.composer.session-old";
const keptText = (id: string, text: string, savedAt = Date.now()) =>
  JSON.stringify({
    version: 1,
    session_id: id,
    saved_at: savedAt,
    text,
    pending: null,
    agentPending: null,
    checkInRequest: null,
  });

it("takes over the text the tab kept before this version, once", () => {
  sessionStorage.setItem(KEPT, keptText("session-keep", "Typed before the update"));
  expect(renderHook(() => useDurableDraft("session-keep")).result.current.state.text).toBe("Typed before the update");
  expect(localStorage.getItem(KEPT)).toContain("Typed before the update");
  expect(sessionStorage.getItem(KEPT)).toBeNull();
});

it("removes every text kept longer than a day at the start, also of a chat that is never opened again", () => {
  localStorage.setItem(OLD_KEY, keptText("session-old", "Old words", Date.now() - 48 * 3_600_000));
  renderHook(() => useDurableDraft("another-chat"));
  expect(localStorage.getItem(OLD_KEY)).toBeNull();
});

it("keeps the text in the tab only where the page can't tell that it is this computer", () => {
  delete (window as Window & { heinzelDesktop?: object }).heinzelDesktop; // a browser at localhost may be a tunnel
  const hook = renderHook(() => useDurableDraft("session-keep"));
  act(() => {
    hook.result.current.update({ text: "Stays in the tab" });
  });
  expect(localStorage.getItem(KEPT)).toBeNull();
  expect(sessionStorage.getItem(KEPT)).toContain("Stays in the tab");
});

it("keeps text again once the app put a new session into the page", () => {
  sessionStorage.setItem("hz.token", "one");
  const hook = renderHook(() => useDurableDraft("session-keep"));
  act(() => dropSessionToken());
  sessionStorage.setItem("hz.token", "two");
  act(() => {
    hook.result.current.update({ text: "After it" });
  });
  expect(localStorage.getItem(KEPT)).toContain("After it");
});

it("does not offer the words another window is sending as a draft", () => {
  const hook = renderHook(() => useDurableDraft("session-keep"));
  const pending = { request_id: "a".repeat(32), message: "On its way" };
  const sending = JSON.stringify({ ...JSON.parse(keptText("session-keep", "On its way\n\nTyped since")), pending });
  localStorage.setItem(KEPT, sending);
  act(() => {
    window.dispatchEvent(new StorageEvent("storage", { key: KEPT, newValue: sending, storageArea: localStorage }));
  });
  expect(hook.result.current.state.text).toBe("Typed since");
});

it("keeps a message that is only a photo, and none that is nothing at all", () => {
  const photo = { ...{ id: "one", kind: "picture" as const, name: "Bed.jpg", bytes: 9, preview: "" } };
  const things = [{ ...photo, says: "", sent: false, here: true, change: false }];
  const first = renderHook(() => useDurableDraft("session-photo"));
  act(() => {
    first.result.current.update({ pending: { request_id: "r-1", message: "", things, place_first: "known:pubmed" } });
  });
  first.unmount();
  const again = renderHook(() => useDurableDraft("session-photo")).result.current.state.pending;
  expect(again).toMatchObject({ message: "", things, place_first: "known:pubmed" });
  const key = "hz.durable.composer.session-photo";
  localStorage.setItem(key, (localStorage.getItem(key) ?? "").replace(JSON.stringify(things), "[]"));
  expect(renderHook(() => useDurableDraft("session-photo")).result.current.recoveryBlocked).toBe(true);
});

const waits = { request_id: "waits-1", message: "Sent, and waits" };
const open = () => renderHook(() => useDurableDraft("session-keep"));
type Open = ReturnType<typeof open>;
const change = (hook: Open, ...what: Parameters<Open["result"]["current"]["update"]>) => {
  let done = false;
  act(() => {
    done = hook.result.current.update(...what);
  });
  return done;
};

it("finds what this window has sent after a reload, though another window wrote over the kept text", () => {
  const first = open();
  change(first, { outbox: [waits] });
  expect(reloadHeld()).toBe(true);
  localStorage.setItem(KEPT, keptText("session-keep", "Typed in the other window"));
  first.unmount();
  const again = open();
  // It does not go by itself any more: nobody knows what the person has seen since.
  const stands = [{ ...waits, held: true, unseen: true }];
  expect(again.result.current.state).toMatchObject({ outbox: stands, text: "Typed in the other window" });
  expect(reloadHeld()).toBe(true);
  change(again, { outbox: undefined, text: "" });
  again.unmount();
  expect(localStorage).toHaveLength(0);
  expect(open().result.current.state.outbox).toBeUndefined();
});

it("forgets what this window has sent when the person signs out", () => {
  change(open(), { outbox: [waits] });
  expect(keptMessages("session-keep")).toHaveLength(1);
  act(() => dropSessionToken());
  expect(JSON.stringify({ ...sessionStorage, ...localStorage })).not.toContain("Sent, and waits");
});

it("writes nothing under another sign-in, whatever still comes in for the one before", () => {
  const authority = authorityEpoch();
  const hook = renderHook(() => useDurableDraft("session-keep", authority));
  sessionStorage.setItem("hz.token", "somebody-else");
  expect(change(hook, { outbox: [waits], text: "Private" })).toBe(false);
  expect(JSON.stringify({ ...sessionStorage, ...localStorage })).not.toMatch(/Private|Sent, and waits/);
});

describe("two windows", () => {
  it("never write over each other's messages", () => {
    const hook = open();
    change(hook, { outbox: [waits] });
    otherWindow("session-keep", "theirs", "outbox");
    change(hook, { text: "typed", outbox: [{ ...waits, held: true }] });
    change(hook, { outbox: undefined });
    expect(keptMessages("session-keep")).toMatchObject([{ place: "outbox", request: { request_id: "theirs" } }]);
    otherWindow("session-keep", "waits-1", "outbox");
    change(hook, { text: "" });
    expect(keptMessages("session-keep")).toHaveLength(2);
  });

  it("let a message go in both once one of them took it back or had it answered", () => {
    const hook = open();
    change(hook, { outbox: [waits, { ...waits, request_id: "waits-2" }] });
    act(() => otherWindow("session-keep", "waits-1"));
    expect(hook.result.current.state.outbox?.map((each) => each.request_id)).toEqual(["waits-2"]);
    change(hook, { text: "typed" });
    expect(keptMessages("session-keep")).toHaveLength(1);
  });

  it("show what the other one is sending as waiting, never as something that failed, and leave it as it is", () => {
    otherWindow("session-keep", "theirs", "pending");
    const before = localStorage.getItem("hz.durable.composer.session-keep/theirs");
    const hook = open();
    expect(hook.result.current.state).toMatchObject({ pending: null, outbox: [{ request_id: "theirs", held: true }] });
    change(hook, { text: "typed" });
    expect(localStorage.getItem("hz.durable.composer.session-keep/theirs")).toBe(before);
    act(() => otherWindow("session-keep", "theirs", "pending", { accepted: true }));
    expect(hook.result.current.state.outbox).toBeUndefined(); // the record has it from now on
  });

  it("hear the end of an answer each for itself, but let go of a message that was taken back before hz had it", () => {
    const hook = open();
    change(hook, { pending: { ...waits, accepted: true } });
    act(() => otherWindow("session-keep", "waits-1"));
    expect(hook.result.current.state.pending).toMatchObject({ request_id: "waits-1" });
    change(hook, { pending: null });
    change(hook, { pending: { ...waits, request_id: "waits-2" } });
    act(() => otherWindow("session-keep", "waits-2"));
    expect(hook.result.current.state.pending).toBeNull();
  });
});

it("keeps what hz never got for longer than a day, and lets go of what hz has", () => {
  change(open(), { text: "typed", outbox: [waits], meanwhile: [{ ...waits, request_id: "said", accepted: true }] });
  cleanup();
  const later = Date.now() + 25 * 3_600_000;
  vi.spyOn(Date, "now").mockReturnValue(later);
  const { state } = open().result.current;
  expect(state).toMatchObject({ text: "", outbox: [{ message: "Sent, and waits", held: true }] });
  expect(state.meanwhile).toBeUndefined();
});

describe("storage that is full or damaged", () => {
  it("takes a message out of the field only when it is kept, and says so", () => {
    const hook = open();
    change(hook, { text: "Send me" });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(change(hook, { text: "", outbox: [waits] }, { whole: true })).toBe(false);
    expect(hook.result.current.state).toMatchObject({ text: "Send me" });
    expect(hook.result.current.state.outbox).toBeUndefined();
    expect(hook.result.current.storageError).toBe(true);
    vi.restoreAllMocks();
    expect(change(hook, { text: "", outbox: [waits] }, { whole: true })).toBe(true);
    expect(hook.result.current.storageError).toBe(false);
    expect(keptMessages("session-keep")).toHaveLength(1);
  });

  it("leaves no half of a message behind when there is room for one part of the change only", () => {
    const hook = open();
    change(hook, { text: "Send me" });
    const set = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (this: Storage, key, value) {
      if (key.endsWith("/waits-1") || String(value).includes("Send me")) return set.call(this, key, value);
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(change(hook, { text: "the rest", outbox: [waits] }, { whole: true })).toBe(false);
    expect(keptMessages("session-keep")).toEqual([]);
    expect(JSON.parse(localStorage.getItem(KEPT) ?? "null").text).toBe("Send me");
  });

  it("is said when nothing can be read at all, and nothing is sent or lost", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    const hook = open();
    expect(hook.result.current.recoveryBlocked).toBe(true);
    expect(change(hook, { text: "x" })).toBe(false);
  });

  it.each([
    ["no JSON", "{"],
    ["another shape", JSON.stringify({ version: 1, place: "outbox" })],
    ["a message without words", JSON.stringify({ version: 1, place: "outbox", request: { request_id: "bad" } })],
  ])("keeps every other message when one entry is damaged (%s)", (_what, raw) => {
    change(open(), { text: "typed", outbox: [waits] });
    cleanup();
    localStorage.setItem("hz.durable.composer.session-keep/bad", raw);
    const hook = open();
    expect(hook.result.current.recoveryBlocked).toBe(true);
    expect(hook.result.current.state).toMatchObject({ text: "typed", outbox: [{ message: "Sent, and waits" }] });
    act(() => void hook.result.current.resolveRecovery());
    expect(hook.result.current).toMatchObject({
      recoveryBlocked: false,
      state: { text: "typed", outbox: [{ message: "Sent, and waits" }] },
    });
    expect(localStorage.getItem("hz.durable.composer.session-keep/bad")).toBeNull();
  });

  it("keeps the messages when the text is damaged", () => {
    change(open(), { text: "typed", outbox: [waits] });
    cleanup();
    localStorage.setItem(KEPT, "{");
    const hook = open();
    expect(hook.result.current.recoveryBlocked).toBe(true);
    act(() => void hook.result.current.resolveRecovery());
    expect(hook.result.current.state).toMatchObject({ text: "", outbox: [{ message: "Sent, and waits" }] });
  });
});
