// What a Heinzel remembers: only what somebody has written, read at one press, changed without losing a word.
import { notifyManager } from "@tanstack/react-query";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { afterEach, expect, it } from "vitest";
import { linkedText } from "@/heinzel/mind";
import { posted, renderPage, sessionId } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { Mind } from "./Mind";

const YOU = "You like short answers.\n\n- Tea, not coffee\n- [Nele](Nele.md) is your sister";
const page = (you = YOU, strangers = false) => ({
  row: { mark: { strangers } },
  sections: [
    { heading: "What I am here for", text: "Your day.", by_hz: true },
    { heading: "To do", text: "- [ ] Water the plants", by_hz: false },
    { heading: "When I work", text: "At 7.", by_hz: true },
    { heading: "What I know about you", text: you, by_hz: false },
    { heading: "What I learned", text: "", by_hz: false },
    { heading: "Who I work with", text: "Nobody yet.", by_hz: false },
    { heading: "Recipes", text: "Soup.", by_hz: false },
  ],
  links_to: [{ title: "Nele", note: "n-0123456789", deleted: null }],
});

function shown(first: object, saved?: (part: { text: string }) => object) {
  let now = first;
  const api = mockApi({
    "/api/heinzel/note": () => now,
    "/api/heinzel/note-section-save": async (request: Request) => {
      const answer = saved?.(await request.clone().json()) ?? now;
      if (!("status" in answer)) now = answer;
      return answer;
    },
  });
  const show = (next: object) => {
    now = next;
  };
  return { ...api, show, ...renderPage(<Works />) };
}
/** The list it is one line of, with the heading that takes the focus once the line is gone. */
function Works() {
  const heading = useRef<HTMLHeadingElement>(null);
  return (
    <>
      <h2 ref={heading} tabIndex={-1}>
        What Helmi works with
      </h2>
      <ul>
        <Mind sessionId={sessionId} name="Helmi" back={heading} />
      </ul>
    </>
  );
}
const open = async () => userEvent.click(await screen.findByRole("button", { name: "What Helmi remembers" }));

it("has a line for each part somebody wrote, and leaves out what stands elsewhere", async () => {
  const { container, calls } = shown(page());
  await open();
  expect(screen.getAllByRole("button").map((row) => row.textContent)).toEqual([
    "What Helmi remembers",
    "What Helmi knows about youYou like short answers. · Tea, not coffee · Nele is your sister",
    "Who Helmi works withNobody yet.",
    "RecipesSoup.",
  ]);
  expect(new URL(calls[0]?.url ?? "").searchParams.get("heinzel")).toBe(sessionId);
  await expectAccessible(container);
});

it("opens a part to read, and saves what the person changed there", async () => {
  const { calls } = shown(page(), ({ text }) => page(text));
  await open();
  const row = await screen.findByRole("button", { name: /^What Helmi knows about you/ });
  await userEvent.click(row);
  expect(row).toHaveAttribute("aria-expanded", "true");
  // Prose shows it as plain words until the page of a note is there; where it leads is checked below.
  expect(screen.getByText("Nele")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Change it" }));
  const field = screen.getByRole("textbox", { name: "What Helmi knows about you" });
  expect(field).toHaveFocus();
  expect(field).toHaveValue(YOU);
  await userEvent.clear(field);
  await userEvent.type(field, "You like long answers.");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
  expect(screen.getByText("You like long answers.")).toBeVisible();
  await waitFor(() => expect(screen.getByRole("button", { name: "Change it" })).toHaveFocus());
  expect(await posted(calls, "/heinzel/note-section-save")[0]?.json()).toEqual({
    heinzel: sessionId,
    heading: "What I know about you",
    text: "You like long answers.",
    before: YOU,
  });
});

it("keeps the person's words when the Heinzel wrote there meanwhile, and shows both", async () => {
  const theirs = page("You moved house.");
  let refused = false;
  const { calls, show } = shown(page(), ({ text }) => {
    if (refused) return page(text);
    refused = true;
    show(theirs);
    return { status: 409, body: { error: "Helmi changed this meanwhile" } };
  });
  await open();
  await userEvent.click(await screen.findByRole("button", { name: /^What Helmi knows about you/ }));
  await userEvent.click(screen.getByRole("button", { name: "Change it" }));
  await userEvent.type(screen.getByRole("textbox"), "!");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Helmi changed this meanwhile.");
  expect(await screen.findByText("You moved house.")).toBeVisible();
  expect(screen.getByRole("textbox")).toHaveValue(`${YOU}!`);
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(posted(calls, "/heinzel/note-section-save")).toHaveLength(2));
  expect(await posted(calls, "/heinzel/note-section-save")[1]?.json()).toMatchObject({ before: "You moved house." });
});

afterEach(() => notifyManager.setScheduler((flush) => setTimeout(flush, 0)));

it.each([
  ["once it is saved", (flush: () => void) => setTimeout(flush, 0)],
  ["also where its line is gone before the save has ended", queueMicrotask],
])("takes a part away with its last word, and keeps the keyboard among the others, %s", async (_, scheduler) => {
  notifyManager.setScheduler(scheduler);
  shown(page(), ({ text }) => page(text));
  await open();
  await userEvent.click(await screen.findByRole("button", { name: /^What Helmi knows about you/ }));
  await userEvent.click(screen.getByRole("button", { name: "Change it" }));
  await userEvent.clear(screen.getByRole("textbox"));
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: /^What Helmi knows/ })).toBeNull());
  const other = screen.getByRole("button", { name: /^Who Helmi works with/ });
  await waitFor(() => expect(other.closest("[tabindex='-1']")).toHaveFocus());
});

it("offers no change for a part hz does not take back, and lets nothing lead into hz where words may be a stranger's", async () => {
  shown(page(YOU, true));
  await open();
  expect(await screen.findByText("Some of this may be somebody else's words.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /^What Helmi knows about you/ }));
  expect(screen.getByText("Nele")).toBeVisible();
  expect(screen.queryByRole("link")).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /^What Helmi knows about you/ }));
  await userEvent.click(screen.getByRole("button", { name: /^Recipes/ }));
  expect(screen.queryByRole("button", { name: "Change it" })).toBeNull();
});

it.each([
  ["it has written nothing", { ...page(""), sections: page("").sections.slice(0, 5) }],
  ["hz keeps no such page yet", { status: 404, body: { detail: "Not Found" } }],
])("shows nothing while %s", async (_, answer) => {
  const { calls } = shown(answer);
  await waitFor(() => expect(calls.length).toBeGreaterThan(0));
  expect(screen.queryByRole("listitem")).not.toBeInTheDocument();
});

it("turns a link from file to file into one the app opens, and leaves every other link alone", () => {
  const links = [
    { title: "Visit of Nele", note: "n-1", deleted: null },
    { title: "Old bike", note: null, deleted: null },
  ];
  expect(linkedText("[v](../birch/visit%20of%20nele.md) [b](Old%20bike.md) [w](https://a.example/x.md)", links)).toBe(
    "[v](/heinzel/note/n-1) [b](Old%20bike.md) [w](https://a.example/x.md)",
  );
});

it("says that only this Heinzel hears what it knows, and leads to what all of them hear", async () => {
  const { router } = shown(page());
  await open();
  await userEvent.click(await screen.findByRole("button", { name: /^What Helmi knows about you/ }));
  expect(screen.getByText(/^Only Helmi hears this\./)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: /^Who Helmi works with/ }));
  expect(screen.getAllByText(/^Only Helmi hears this\./)).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "My profile" }));
  await waitFor(() => expect(router.state.location.pathname).toBe("/profile"));
});
