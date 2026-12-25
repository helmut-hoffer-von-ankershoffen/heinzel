// "Ask <Name>": a sentence on a line of its own in the Heinzel's box, and the cursor after it (bead 3aql8).
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";
import { shell } from "@/test/fixtures";
import { sessionId } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";
import { prefillDurableDraft } from "./durableDraft";

const FIRST = "On my Today page the card “Weather” says: sunny";

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  mockApi({
    ...shell,
    "/api/heinzel/sessions": { sessions: [{ session_id: sessionId, name: "Pip", state: "awake", last_seq: 1 }] },
    "/api/heinzel/session": { session_id: sessionId, heinzel_id: sessionId, name: "Pip", messages: [] },
  });
});

const composer = async () => {
  const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
  return (await chat.findByRole("textbox", { name: "Message Pip" })) as HTMLTextAreaElement;
};

it("lets one write on after a text that waited for the chat, and after one that joins it", async () => {
  prefillDurableDraft(sessionId, `${FIRST}\n`);
  renderAt("/doctor");
  const box = await composer();
  await waitFor(() => expect(box).toHaveValue(`${FIRST}\n`));
  const user = userEvent.setup();
  box.setSelectionRange(0, 0);
  act(() => {
    prefillDurableDraft(sessionId, "Tell me about uv.\n");
  });
  await waitFor(() => expect(box).toHaveValue(`${FIRST}\n\nTell me about uv.\n`));
  expect(box.selectionStart).toBe(box.value.length);
  box.focus();
  await user.keyboard("What is it?");
  expect(box).toHaveValue(`${FIRST}\n\nTell me about uv.\nWhat is it?`);
});
