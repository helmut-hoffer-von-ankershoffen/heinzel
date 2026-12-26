import { afterEach, beforeEach, expect, it } from "vitest";
import { ownComputer } from "@/test/ownComputer";
import { prefillDurableDraft, queueDurableSend, takeDurableSend } from "./durableDraft";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
beforeEach(ownComputer);
afterEach(() => sessionStorage.clear());

it("queues text to send at once in an empty composer, taken once when the chat shows that text (ADR 0170)", () => {
  expect(queueDurableSend(id, "Status?", "link")).toBe("queued");
  expect(JSON.parse(localStorage.getItem(`hz.durable.composer.${id}`) ?? "{}").text).toBe("Status?");
  expect(takeDurableSend(id, "Something else")).toBeNull();
  expect(takeDurableSend(id, "Status?")).toBe("link");
  expect(takeDurableSend(id, "Status?")).toBeNull();
  // What the person typed into a box of the app stays theirs.
  localStorage.removeItem(`hz.durable.composer.${id}`);
  expect(queueDurableSend(id, "Status?", "typed")).toBe("queued");
  expect(takeDurableSend(id, "Status?")).toBe("typed");
});

it("never sends over a draft: the text joins it and waits for the person", () => {
  expect(prefillDurableDraft(id, "My own words")).toBe(true);
  expect(queueDurableSend(id, "Status?", "link")).toBe("busy");
  expect(JSON.parse(localStorage.getItem(`hz.durable.composer.${id}`) ?? "{}").text).toBe("My own words\n\nStatus?");
  expect(takeDurableSend(id, "My own words\n\nStatus?")).toBeNull();
});

it("lets a queued send lapse when the chat doesn't show it in time", () => {
  let now = 1_000;
  expect(queueDurableSend(id, "Status?", "link", () => now)).toBe("queued");
  now += 60_001;
  expect(takeDurableSend(id, "Status?", () => now)).toBeNull();
});
