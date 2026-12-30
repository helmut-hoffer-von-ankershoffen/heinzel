import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { dropSessionToken } from "@/api/token";
import { reloadHeld } from "@/features/runtime/updates/work";
import { ownComputer } from "@/test/ownComputer";
import { useDurableDraft } from "./durableDraft";

beforeEach(ownComputer);
afterEach(() => {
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

it("finds what this window has sent after a reload, though another window wrote over the kept text", () => {
  const first = renderHook(() => useDurableDraft("session-keep"));
  const outbox = [{ request_id: "waits-1", message: "Sent, and waits" }];
  act(() => {
    first.result.current.update({ outbox });
  });
  expect(reloadHeld()).toBe(true);
  localStorage.setItem(KEPT, keptText("session-keep", "Typed in the other window"));
  first.unmount();
  const again = renderHook(() => useDurableDraft("session-keep"));
  expect(again.result.current.state).toMatchObject({ outbox, text: "Typed in the other window" });
  act(() => {
    again.result.current.update({ outbox: undefined, text: "" });
  });
  again.unmount();
  expect(sessionStorage).toHaveLength(0);
  expect(renderHook(() => useDurableDraft("session-keep")).result.current.state.outbox).toBeUndefined();
});

it("forgets what this window has sent when the person signs out", () => {
  const hook = renderHook(() => useDurableDraft("session-keep"));
  act(() => {
    hook.result.current.update({ outbox: [{ request_id: "waits-1", message: "Sent, and waits" }] });
  });
  expect(Object.values(sessionStorage).join()).toContain("Sent, and waits");
  act(() => dropSessionToken());
  expect(Object.values(sessionStorage).join()).not.toContain("Sent, and waits");
});
