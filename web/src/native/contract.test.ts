import { describe, expect, it, vi } from "vitest";
import { chatSlug, createContract, type Handlers, parseChatLink } from "./contract";

const ID = "6f1c2a4e-3b5d-4c7e-9f10-2a3b4c5d6e7f";
const handlers = (over: Partial<Handlers> = {}): Handlers => ({
  menu: vi.fn(() => true),
  openChat: vi.fn(async () => true as const),
  compose: vi.fn(async () => true as const),
  ...over,
});

describe("Native actions contract v1 (ADR 0170)", () => {
  it("answers a v1 envelope with an acknowledgement and runs its action", async () => {
    const run = handlers();
    const contract = createContract(run);
    expect(contract.versions).toEqual([1]);
    expect(await contract.deliver({ v: 1, id: ID, action: "open-chat", args: { heinzel: "ada" } })).toEqual({
      id: ID,
      ok: true,
    });
    expect(run.openChat).toHaveBeenCalledWith({ heinzel: "ada", session: undefined });
  });

  it("refuses another version, an unknown action and a malformed envelope, with a closed reason", async () => {
    const contract = createContract(handlers());
    expect(await contract.deliver({ v: 2, id: ID, action: "open-chat", args: {} })).toEqual({
      id: ID,
      ok: false,
      reason: "unsupported-version",
    });
    expect(await contract.deliver({ v: 1, id: ID.replace("6f", "7f"), action: "erase", args: {} })).toMatchObject({
      ok: false,
      reason: "unknown-action",
    });
    expect(await contract.deliver({ v: 1, id: "not-a-uuid", action: "open-chat", args: {} })).toMatchObject({
      ok: false,
      reason: "invalid",
    });
    expect(
      await contract.deliver({ v: 1, id: ID.replace("6f", "8f"), action: "compose", args: { heinzel: "ada" } }),
    ).toMatchObject({ ok: false, reason: "invalid" });
  });

  it("answers a re-delivered id with its first acknowledgement and runs the action once", async () => {
    const run = handlers({ compose: vi.fn(async () => "busy" as const) });
    const contract = createContract(run);
    const envelope = { v: 1, id: ID, action: "compose", args: { heinzel: "ada", text: "Status?" } };
    const first = await contract.deliver(envelope);
    expect(first).toEqual({ id: ID, ok: false, reason: "busy" });
    expect(await contract.deliver(envelope)).toEqual(first);
    expect(run.compose).toHaveBeenCalledTimes(1);
  });

  it("lets a shell retry an id the page wasn't ready for", async () => {
    let ready = false;
    const run = handlers({ openChat: vi.fn(async () => (ready ? (true as const) : ("not-ready" as const))) });
    const contract = createContract(run);
    const envelope = { v: 1, id: ID, action: "open-chat", args: { heinzel: "ada" } };
    expect(await contract.deliver(envelope)).toMatchObject({ ok: false, reason: "not-ready" });
    ready = true;
    expect(await contract.deliver(envelope)).toEqual({ id: ID, ok: true });
  });

  it("forgets an id after ten minutes and keeps only the last 64", async () => {
    let now = 0;
    const run = handlers();
    const contract = createContract(run, () => now);
    const envelope = (id: string) => ({ v: 1, id, action: "open-chat", args: { heinzel: "ada" } });
    await contract.deliver(envelope(ID));
    now = 10 * 60 * 1000 + 1;
    await contract.deliver(envelope(ID));
    expect(run.openChat).toHaveBeenCalledTimes(2);
    for (let index = 0; index < 64; index++)
      await contract.deliver(envelope(`${ID.slice(0, -2)}${index.toString(16).padStart(2, "0")}`));
    await contract.deliver(envelope(ID));
    expect(run.openChat).toHaveBeenCalledTimes(2 + 64 + 1);
  });

  it("refuses text over the chat's 4,000 characters without sending anything", async () => {
    const run = handlers();
    const contract = createContract(run);
    expect(
      await contract.deliver({ v: 1, id: ID, action: "compose", args: { heinzel: "ada", text: "x".repeat(4001) } }),
    ).toMatchObject({ ok: false, reason: "invalid" });
    expect(run.compose).not.toHaveBeenCalled();
  });

  it("still takes a v0 menu string as before", async () => {
    const run = handlers();
    expect(await createContract(run).deliver("settings")).toBe(true);
    expect(run.menu).toHaveBeenCalledWith("settings");
  });

  it("names a Heinzel's chat by a slug of its name, and reads a chat link's fragment", () => {
    expect(chatSlug("Ada Lovelace")).toBe("ada-lovelace");
    expect(chatSlug("  Morning   check! ")).toBe("morning-check");
    expect(
      parseChatLink("#w=https%3A%2F%2Fmini.example&chat=ada/hz-01ARZ3NDEKTSV4RRFFQ69G5FAV&text=Hi%20there"),
    ).toEqual({
      heinzel: "ada",
      session: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV",
      text: "Hi there",
    });
    expect(parseChatLink("#chat=ada")).toEqual({ heinzel: "ada", session: undefined, text: undefined });
    expect(parseChatLink("#settings")).toBeNull();
  });
});
