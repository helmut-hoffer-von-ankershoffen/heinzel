// The second click of a double-click, and one that comes right after a card went away, land on a card nobody has read.
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { proposal } from "@/test/chat";
import { renderPage } from "@/test/heinzelPage";
import { pip } from "@/test/jobs";
import { mockApi } from "@/test/render";

const letter = { whom: ["emma@example.com"], subject: "Re: Saturday", text: "Dear Emma, yes.", leaves: "", more: [] };
const mail = { ...proposal, id: "a1", module: "mail", operation: "post-answer", values: [], letter };
const connected = { ...proposal, module: "mcp:1", operation: "delete_page" };
const tool = { ...connected, id: "a2", does: "use “delete page” of the connected server “Wiki”" };
const later = { ...tool, id: "a3", operation: "rename_page", does: "use “rename page” of the connected server “Wiki”" };

/** A chat with these cards; one that is answered is gone. Says which were pressed. */
function hz(...cards: (typeof tool | typeof mail)[]) {
  let actions: object[] = cards;
  const chat = () => ({
    id: "0123456789abcdef",
    personal_session_id: pip,
    context: { kind: "heinzel", ref: pip },
    actions,
    messages: [],
  });
  const ends = (status: string) => (request: Request) => {
    const id = new URL(request.url).searchParams.get("action");
    actions = actions.map((each) => ("id" in each && each.id === id ? { ...each, status } : each));
    return chat();
  };
  const { calls } = mockApi({
    "/api/system/runner/chat/heinzel-actions": () => [chat()],
    "/api/system/runner/chat/confirm": ends("done"),
    "/api/system/runner/chat/decline": ends("declined"),
  });
  renderPage(<HeinzelActions sessionId={pip} name="Pip" refresh="1" />);
  return () =>
    calls
      .map(({ url }) => new URL(url))
      .filter(({ pathname }) => /confirm|decline/.test(pathname))
      .map(({ pathname, searchParams }) => `${pathname.split("/").at(-1)} ${searchParams.get("action")}`);
}

afterEach(() => vi.restoreAllMocks());

it.each(["Do it", "Not now"])("takes the second click of a double-click for no answer: %s", async (name) => {
  const pressed = hz(tool);
  const button = await screen.findByRole("button", { name });
  fireEvent.click(button, { detail: 2 }); // the first one was on the card that is gone
  fireEvent.click(button, { detail: 1 });
  await waitFor(() => expect(button).not.toBeInTheDocument());
  expect(pressed()).toHaveLength(1);
});

it("takes no press on the card that moves up before it can be read", async () => {
  let now = 1000;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  const pressed = hz(mail, tool, later);
  fireEvent.click(await screen.findByRole("button", { name: /^Approve/ }), { detail: 1 });
  await waitFor(() => expect(screen.queryByRole("button", { name: /^Approve/ })).not.toBeInTheDocument());
  const next = () => screen.getAllByRole("button", { name: "Do it" })[0] as HTMLElement;
  await waitFor(() => expect(next()).toBeEnabled());
  now += 599;
  fireEvent.click(next(), { detail: 1 });
  expect(pressed()).toEqual(["confirm a1"]);
  now += 1;
  fireEvent.click(next(), { detail: 1 });
  await waitFor(() => expect(pressed()).toEqual(["confirm a1", "confirm a2"]));
});
