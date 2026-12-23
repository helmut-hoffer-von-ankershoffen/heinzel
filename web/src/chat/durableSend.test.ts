import { afterEach, beforeEach, expect, it } from "vitest";
import { ownComputer } from "@/test/ownComputer";
import { prefillDurableDraft, queueDurableSend, takeDurableSend } from "./durableDraft";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
beforeEach(ownComputer);
afterEach(() => sessionStorage.clear());

it("queues text to send at once in an empty composer, taken once when the chat shows that text (ADR 0170)", () => {
  expect(queueDurableSend(id, "Status?")).toBe("queued");
  expect(JSON.parse(localStorage.getItem(`hz.durable.composer.${id}`) ?? "{}").text).toBe("Status?");
  expect(takeDurableSend(id, "Something else")).toBe(false);
  expect(takeDurableSend(id, "Status?")).toBe(true);
  expect(takeDurableSend(id, "Status?")).toBe(false);
});

it("never sends over a draft: the text joins it and waits for the person", () => {
  expect(prefillDurableDraft(id, "My own words")).toBe(true);
  expect(queueDurableSend(id, "Status?")).toBe("busy");
  expect(JSON.parse(localStorage.getItem(`hz.durable.composer.${id}`) ?? "{}").text).toBe("My own words\n\nStatus?");
  expect(takeDurableSend(id, "My own words\n\nStatus?")).toBe(false);
});

it("lets a queued send lapse when the chat doesn't show it in time", () => {
  let now = 1_000;
  expect(queueDurableSend(id, "Status?", () => now)).toBe("queued");
  now += 60_001;
  expect(takeDurableSend(id, "Status?", () => now)).toBe(false);
});
