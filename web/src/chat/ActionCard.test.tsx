// A change that waits for the person's press says whose wish it is.
import { screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { proposal } from "@/test/chat";
import { renderPage } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";

it("names the program outside that asked for a change at a connected place", async () => {
  const note = "“Larch agent”, a program outside, asked for this.";
  const card = {
    ...proposal,
    id: "a1",
    does: "use “renew” of the connected server “Library”",
    more: "It prepared this while nobody watched.",
    note,
  };
  mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [
      {
        id: "0123456789abcdef",
        personal_session_id: session,
        context: { kind: "heinzel", ref: session },
        actions: [card],
        messages: [],
      },
    ],
  });
  renderPage(<HeinzelActions sessionId={session} name="Pip" refresh="1" />);
  const shown = await screen.findByRole("region", { name: /^Pip wants to use/ });
  const line = within(shown).getByText(note);
  const [press] = within(shown).getAllByRole("button");
  expect(line.compareDocumentPosition(press as HTMLElement)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  expect(within(shown).getByText(card.more)).toBeInTheDocument();
  await expectAccessible(shown);
});
