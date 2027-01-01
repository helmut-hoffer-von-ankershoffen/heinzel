// What a message between Heinzels says of itself in a chat: from whom, for whom, and into which topic.
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { CrewTalk } from "./CrewTalk";
import type { Address, CrewMessage } from "./types";

const HELMI = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const here = (heinzel: string, name: string): Address => ({ heinzel, name, workspace: "", workspace_name: "" });
const helmi = here(HELMI, "Helmi");
const nele = here("hz-01ARZ3NDEKTSV4RRFFQ69G5FAW", "Nele");
const bruno = here("hz-01ARZ3NDEKTSV4RRFFQ69G5FAX", "Bruno");
const ada: Address = { ...here("hz-01ARZ3NDEKTSV4RRFFQ69G5FAY", "Ada"), workspace: "ws-1", workspace_name: "birch" };

const message = (by: Address | null, to: Address[], more: Partial<CrewMessage> = {}): CrewMessage => ({
  message_id: "msg-1",
  kind: "message",
  by,
  to,
  text: "We practise at eight.",
  at: "2026-12-26T12:00:00Z",
  answers: null,
  answer_in: "",
  waits: false,
  written_in: "",
  chain: { chain_id: "msg-1", step: 1, own_word: true, outside: false },
  reached: [],
  ...more,
});
function show(one: CrewMessage, folded = false) {
  mockApi({ "/api/heinzel/message-cancel": () => ({}) });
  render(
    <Providers client={queryClient()}>
      <MemoryRouter>
        <CrewTalk messages={[one]} folded={folded} open={false} onOpen={() => {}} sessionId={HELMI} known={new Map()} />
      </MemoryRouter>
    </Providers>,
  );
  return screen.getByRole("region", { name: "Between Heinzels" }).textContent ?? "";
}

describe("a message between Heinzels", () => {
  it("says from whom it is, and from which computer", () => {
    expect(show(message(ada, [helmi, bruno]))).toMatch(/Ada\s*on birch\s*also to Bruno/);
  });
  it("names the topic it was written into, not all who follow it", () => {
    const said = show(message(helmi, [nele, bruno], { topics: ["choir"] }));
    expect(said).toMatch(/Told\s*#choir/);
    expect(said).not.toMatch(/Nele|Bruno/);
  });
  it("names the topic also when nobody follows it", () => {
    expect(show(message(helmi, [], { topics: ["choir"] }))).toMatch(/Told\s*#choir/);
  });
  it("says that the person wrote into the topic", () => {
    expect(show(message(null, [helmi], { topics: ["choir"] }))).toMatch(/You\s*in #choir/);
  });
  it("says the same in one line", () => {
    expect(show(message(nele, [helmi], { topics: ["choir"] }), true)).toContain(
      "Nele in #choir: We practise at eight.",
    );
  });
});

it("offers one cancellation per waiting Mac and keeps the task deadline visible", async () => {
  const away = { ...bruno, workspace: ada.workspace, workspace_name: ada.workspace_name };
  const reached = [away, ada].map((to) => ({
    to,
    state: "not-delivered-yet" as const,
    why: "",
    at: "2027-01-03T08:00:00Z",
    over: false,
  }));
  const shown = show(message(helmi, [ada, away], { reached, deadline: "2027-01-03T12:00:00Z" }));
  expect(shown).toContain("Start by");
  fireEvent.click(screen.getByRole("button", { name: "Cancel delivery to birch" }));
  expect(await screen.findByText(/Further delivery stopped/)).toBeInTheDocument();
});

it("does not offer to recall a message another Mac already received", () => {
  show(
    message(helmi, [ada], {
      reached: [{ to: ada, state: "arrived", why: "", at: "2027-01-03T08:00:00Z", over: false }],
    }),
  );
  expect(screen.queryByRole("button", { name: /Cancel delivery/ })).toBeNull();
});

it("distinguishes a stopped retry from a confirmed refusal after refresh", () => {
  const text = show(
    message(helmi, [ada], {
      reached: [{ to: ada, state: "not-delivered-yet", why: "Deadline", at: "2027-01-03T08:00:00Z", over: true }],
    }),
  );
  expect(text).toContain("may already have received");
  expect(screen.queryByRole("button", { name: /Cancel delivery/ })).toBeNull();
});
