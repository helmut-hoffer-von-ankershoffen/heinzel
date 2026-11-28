import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { reloadHeld } from "@/features/runtime/updates/work";
import { useDurableDraft } from "./durableDraft";

afterEach(() => sessionStorage.clear());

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
