// What a chat runs on: the button's words, a press that changes it for this chat, and nothing at all from an older hz.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import type { SchemaSessionMessage } from "@/api/schema";
import { Providers, queryClient } from "@/app/providers";
import { mockApi } from "@/test/render";
import { ModelButton } from "./ModelButton";
import { FromHereOn, ModelWindow } from "./ModelWindow";
import { useChatModel } from "./useChatModel";

const id = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const sonnet = { model: "claude-sonnet-5-6", title: "Sonnet 5.6", effort: "medium", effort_title: "Medium" };
const haiku = { model: "claude-haiku-5-5", title: "Haiku 5.5", effort: "low", effort_title: "Low" };
const low = { effort: "low", title: "Low" };
const offer = { usable: true, why_not: "", usual_effort: "low" };
const view = {
  ...{ session_id: id, chosen: null as object | null, next: sonnet, usual: sonnet, problem: null, limit: null },
  models: [
    { ...offer, ...sonnet, line: "Good at nearly everything.", efforts: [low, { effort: "medium", title: "Medium" }] },
    { ...offer, ...haiku, line: "The fastest.", efforts: [low] },
    { ...offer, model: "claude-fable-5-2", title: "Fable 5.2", line: "Deep.", efforts: [low], usable: false },
  ],
};
const messages = [{ id: "m1", seq: 1, role: "assistant", billing: "plan", ran_on: sonnet }];

function Chat({ answering }: { answering: boolean }) {
  const all = messages as unknown as SchemaSessionMessage[];
  const model = useChatModel(id, all, answering);
  return (
    <div data-chat="">
      <FromHereOn of={model} />
      <ModelWindow of={model} name="Helmi" messages={all} />
      {model.offers && <ModelButton of={model} name="Helmi" />}
    </div>
  );
}

function show(answers: Record<string, unknown>, answering = false) {
  mockApi(answers);
  render(
    <Providers client={queryClient()}>
      <Chat answering={answering} />
    </Providers>,
  );
  return { user: userEvent.setup() };
}

it("changes the model for this chat, and says so in the talk", async () => {
  const chosen = { model: haiku.model, effort: "low", by: "person" };
  const { user } = show(
    { "/api/heinzel/chat-model": view, "/api/heinzel/set-chat-model": { ...view, chosen, next: haiku } },
    true,
  );
  await user.click(await screen.findByRole("button", { name: "Sonnet 5.6 · Medium: what Helmi answers with" }));
  // A subscription pays: no word about cost.
  expect(screen.getByText("How long it thinks before it answers.")).toBeInTheDocument();
  expect(screen.getByRole("radio", { name: /^Fable/ })).toHaveAttribute("aria-disabled", "true");
  await user.click(screen.getByRole("radio", { name: /^Haiku/ }));
  expect(await screen.findByText("From here on: Haiku 5.5, low")).toBeInTheDocument();
  expect(screen.getByText(/^The answer that is being written stays as it began/)).toBeInTheDocument();
  expect(screen.getByText("Only in this chat. Its jobs stay on Sonnet 5.6.")).toBeInTheDocument();
  // One effort alone is no choice.
  expect(screen.queryByText("Effort")).toBeNull();
});

it("shows nothing where hz knows no choice", async () => {
  show({ "/api/heinzel/chat-model": { ...view, models: [] } });
  await waitFor(() => expect(vi.mocked(fetch)).toHaveBeenCalled());
  expect(screen.queryByRole("button")).toBeNull();
});
