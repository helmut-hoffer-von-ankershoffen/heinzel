import { waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import type { Ack } from "./contract";
import { resolveHeinzel } from "./useNativeContract";

const ada = { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", name: "Ada Lovelace", state: "awake" };
const old = { session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW", name: "Old helper", state: "retired" };
type Contract = { versions: number[]; deliver: (raw: unknown) => Promise<Ack | boolean> };
const contract = () => (window as Window & { heinzelNativeContract?: Contract }).heinzelNativeContract;

afterEach(() => {
  sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("The page's native contract (ADR 0170)", () => {
  it("names a Heinzel by id or slug, and never tells an unknown one", () => {
    expect(resolveHeinzel(undefined, { heinzel: "ada-lovelace" })).toBe("not-ready");
    expect(resolveHeinzel([ada, old], { heinzel: "ada-lovelace" })).toBe(ada.session_id);
    expect(resolveHeinzel([ada, old], { heinzel: ada.session_id })).toBe(ada.session_id);
    expect(resolveHeinzel([ada, old], { heinzel: "grace" })).toBe("not-found");
    expect(resolveHeinzel([ada, old], { heinzel: "ada-lovelace", session: old.session_id })).toBe("not-found");
    expect(resolveHeinzel([ada, old], { heinzel: "old-helper" })).toBe("refused");
  });

  it("publishes v1 and answers an unknown Heinzel not-found", async () => {
    mockApi({ ...shell, "/api/heinzel/sessions": { sessions: [ada] } });
    renderAt("/");
    await waitFor(() => expect(contract()?.versions).toEqual([1]));
    const id = "6f1c2a4e-3b5d-4c7e-9f10-2a3b4c5d6e7f";
    await waitFor(async () =>
      expect(await contract()?.deliver({ v: 1, id, action: "open-chat", args: { heinzel: "grace" } })).toEqual({
        id,
        ok: false,
        reason: "not-found",
      }),
    );
  });

  it("opens the chat a link names and sends its text, then clears the fragment", async () => {
    const sent: string[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions: [ada] },
      "/api/heinzel/session": { session_id: ada.session_id, name: ada.name, messages: [] },
      "/api/heinzel/answer-chat": async (request: Request) => {
        const body = await request.json();
        return {
          session_id: ada.session_id,
          request_id: body.request_id,
          message: { id: "a", seq: 2, role: "assistant" },
        };
      },
      "/api/heinzel/chat": async (request: Request) => {
        const body = await request.json();
        sent.push(body.message);
        return { session_id: ada.session_id, request_id: body.request_id, disposition: "queued", inbox_position: 1 };
      },
    });
    window.history.replaceState(null, "", "/#chat=ada-lovelace&text=Hello%20Ada");
    renderAt("/");
    await waitFor(() => expect(window.location.hash).toBe(""));
    await waitFor(() => expect(sent).toEqual(["Hello Ada"]), { timeout: 5000 });
  });
});
