// The card for a search and the lines under an answer (ADR 0213): the exact words, who gets them, and only a press.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import type { SchemaHeinzelSearches, SchemaPageRead, SchemaSearched } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { SearchedFor } from "@/heinzel/SearchedFor";
import { dataRights } from "@/test/dataRights";
import { posted, sessionId } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { SearchQuestion, TurnSearched } from "./SearchQuestion";

const question = {
  kind: "search" as const,
  id: `search-${"a".repeat(32)}`,
  words: "last train Bremen \u202etonight",
  goes_to: "Anthropic",
  asked_at: "2026-03-04T19:00:00Z",
};

function show(found: Partial<SchemaHeinzelSearches>, answers: Record<string, unknown> = {}, busy = false) {
  sessionStorage.setItem("hz.token", "test-token");
  const { calls } = mockApi({
    ...dataRights(sessionId),
    "/api/heinzel/web-searches": () => ({ session_id: sessionId, question: null, turns: [], ...found }),
    ...answers,
  });
  const onGoOn = vi.fn();
  const shown = render(
    <Providers client={queryClient()}>
      <SearchQuestion sessionId={sessionId} name="Helga" newest="1" busy={busy} onGoOn={onGoOn} />
    </Providers>,
  );
  return { calls, onGoOn, ...shown };
}

describe("the card of a search", () => {
  it("shows the exact words, also what nobody would see, and who gets them", async () => {
    const { container } = show({ question });
    const card = await screen.findByRole("region", { name: "Helga wants to search the web." });
    expect(card).toHaveAccessibleDescription(/^Exactly these words go to Anthropic:/);
    expect(within(card).getByText("last train Bremen \\u{202e}tonight")).toBeInTheDocument();
    expect(card).toHaveTextContent("Nothing goes out before you press.");
    expect(
      within(card)
        .getAllByRole("button")
        .map((one) => one.textContent),
    ).toEqual(["Search for this", "No"]);
    expect(card).not.toHaveTextContent(question.id);
    await expectAccessible(container);
  });

  it("shows the whole address of a page it wants to open, and asks for that one", async () => {
    const words = "https://example.org/larch?who=ada&more=1";
    const { container } = show({ question: { ...question, kind: "page", words, goes_to: "example.org" } });
    const card = await screen.findByRole("region", { name: "Helga wants to open a page in the web." });
    expect(card).toHaveAccessibleDescription(`Exactly this address goes to example.org: ${words}`);
    expect(within(card).queryByRole("link")).toBeNull();
    expect(within(card).getByRole("button", { name: "Open this page" })).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("says that a press also opens the pages found", async () => {
    const { container } = show({ question: { ...question, kind: "pages" } });
    const card = await screen.findByRole("region", { name: "Helga wants to search the web and open what it finds." });
    expect(card).toHaveAccessibleDescription(
      /^Exactly these words go to Anthropic, and then Helga opens pages it finds:/,
    );
    expect(card).toHaveTextContent("Whoever owns a page can see that it was opened.");
    expect(within(card).getByRole("button", { name: "Search and open pages" })).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("asks one time for all pictures of an answer, each on its own line", async () => {
    const words = "Robin\nhttps://larch.org/a?who=ada";
    const { container } = show({
      question: { ...question, kind: "pictures", words, goes_to: "Wikipedia and larch.org" },
    });
    const card = await screen.findByRole("region", { name: "Helga wants to show you pictures from the web." });
    expect(card).toHaveAccessibleDescription(/exactly these names and addresses go to Wikipedia and larch\.org:/);
    expect(card.querySelector("blockquote")?.textContent).toBe(words);
    expect(within(card).getByRole("button", { name: "Show these pictures" })).toBeInTheDocument();
    await expectAccessible(container);
  });

  it("has no answer chosen, focused or pressed by a key elsewhere", async () => {
    const { calls } = show({ question });
    const buttons = within(await screen.findByRole("region", { name: /wants to search/ })).getAllByRole("button");
    expect(new Set(buttons.map((one) => one.className)).size).toBe(1);
    for (const one of buttons) expect(one).not.toHaveFocus();
    await userEvent.setup().keyboard("{Enter}");
    expect(posted(calls, "/answer-web-search")).toEqual([]);
  });

  it.each([
    ["Search for this", "yes"],
    ["No", "no"],
  ])("takes %s from the keyboard, once, and goes on with hz's words", async (label, answer) => {
    const user = userEvent.setup();
    const request = { request_id: "search-answer-1", message: "Yes, search the web for that." };
    const { calls, onGoOn } = show({ question }, { "/api/heinzel/answer-web-search": () => request });
    const button = await screen.findByRole("button", { name: label });
    await waitFor(() => expect(button).toBeEnabled());
    button.focus();
    await user.keyboard("{Enter}{Enter}");
    await waitFor(() => expect(onGoOn).toHaveBeenCalledWith(request));
    const [press, ...more] = posted(calls, "/answer-web-search");
    expect(more).toEqual([]);
    expect(await press?.json()).toEqual({ session_id: sessionId, question: question.id, answer });
    expect(screen.getByRole("region", { name: "Helga asks about a search" })).toHaveFocus();
  });

  it("is not there while the Heinzel answers, or when it asks nothing", async () => {
    const { container } = show({ question }, {}, true);
    await waitFor(() => expect(container.querySelector("section")).toBeNull());
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("the pages an answer read", () => {
  const page = (more: Partial<SchemaPageRead> = {}): SchemaPageRead => ({
    address: "https://example.org/larch?a=1",
    why: "",
    saved: "",
    at: "2026-03-04T19:00:00Z",
    ...more,
  });

  it("stand below it, each with a way there that tells the site nothing of hz", async () => {
    const { container } = render(<SearchedFor searched={[]} read={[page()]} />);
    const link = screen.getByRole("link", { name: "Open example.org" });
    expect(link).toHaveAttribute("href", "https://example.org/larch?a=1");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
    expect(screen.getByRole("listitem")).toHaveTextContent("Read: https://example.org/larch?a=1");
    await expectAccessible(container);
  });

  it("say what was saved, and why one was not read", () => {
    render(<SearchedFor searched={[]} read={[page({ saved: "larch.pdf" }), page({ why: "it wants a sign-in" })]} />);
    const [saved, not] = screen.getAllByRole("listitem");
    expect(saved).toHaveTextContent("Read and saved in Files as larch.pdf: https://example.org/larch?a=1");
    expect(not).toHaveTextContent("Not read (it wants a sign-in): https://example.org/larch?a=1");
  });
});

describe("what was searched for", () => {
  const one = (more: Partial<SchemaSearched> = {}): SchemaSearched => ({
    words: "last train Bremen",
    goes_to: "Brave Search",
    found: 7,
    why: "",
    instead: "",
    read: 0,
    ...more,
  });

  it("says who searched, for which words, and nothing of what was found", async () => {
    const { container } = render(<SearchedFor searched={[one()]} />);
    expect(screen.getByText("Brave Search searched for: last train Bremen")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    await expectAccessible(container);
  });

  it("says when nothing was found, and why something was not found out", () => {
    const why = "the search does not answer now";
    render(<SearchedFor searched={[one({ found: 0 }), one({ found: 0, why })]} />);
    expect(screen.getByText("Brave Search searched for: last train Bremen. Nothing found.")).toBeInTheDocument();
    expect(
      screen.getByText("Searched for: last train Bremen. Not found out: the search does not answer now."),
    ).toBeInTheDocument();
  });

  it("says why the Heinzel's own AI did it", () => {
    const instead = "Brave Search: it did not take your key";
    render(<SearchedFor searched={[one({ goes_to: "Anthropic", instead })]} />);
    expect(
      screen.getByText("Brave Search: it did not take your key. Anthropic searched for: last train Bremen"),
    ).toBeInTheDocument();
  });

  it("says the reason once, however many searches heard it", () => {
    const instead = "Brave Search: it did not take your key";
    const words = ["larch", "pine", "fir"];
    render(<SearchedFor searched={words.map((each) => one({ words: each, goes_to: "Anthropic", instead }))} />);
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      `${instead}. Anthropic searched for: larch`,
      "Anthropic searched for: pine",
      "Anthropic searched for: fir",
    ]);
  });

  it("says it once also where nobody searched", () => {
    const why = "Brave Search: it refused this search";
    render(<SearchedFor searched={[one({ words: "larch", why }), one({ words: "pine", why })]} />);
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      `Searched for: larch. Not found out: ${why}.`,
      "Searched for: pine. Not found out.",
    ]);
  });

  const mend = { service: "Brave Search", to: "/?settings=web-search" };
  const below = (instead: string) =>
    render(
      <MemoryRouter>
        <SearchedFor searched={[one({ goes_to: "Anthropic", instead })]} mend={mend} />
      </MemoryRouter>,
    );

  it.each([
    "it has no key yet",
    "it did not take your key",
    "your plan there does not include this search",
    "it refused this search",
  ])("leads to the key where it can be the cause: %s", (why) => {
    below(`Brave Search: ${why}`);
    expect(screen.getByRole("link", { name: "Check the key of Brave Search" })).toBeInTheDocument();
  });

  it.each([
    "your 1,000 searches of this month are used up",
    "all Heinzels together reached your limit of $5.00 a month",
    "your searches there are used up for this month",
    "it was asked too often just now",
    "it does not answer now",
  ])("does not blame the key for: %s", (why) => {
    below(`Brave Search: ${why}`);
    expect(screen.getByRole("listitem")).toHaveTextContent(why);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("leads from the reason to the key's field, once", async () => {
    sessionStorage.setItem("hz.token", "test-token");
    const instead = "Brave Search: your plan there does not include this search";
    const searched = ["larch", "pine"].map((words) => one({ words, goes_to: "Anthropic", instead }));
    mockApi({
      "/api/heinzel/web-searches": () => ({
        session_id: sessionId,
        question: null,
        turns: [{ turn_id: "turn-1", searched, read: [] }],
      }),
      "/api/heinzel/web-search-standing": () => ({ service: "Brave Search", key: "kept" }),
    });
    const { container } = render(
      <MemoryRouter>
        <Providers client={queryClient()}>
          <TurnSearched sessionId={sessionId} turnId="turn-1" newest="1" />
        </Providers>
      </MemoryRouter>,
    );
    const way = await screen.findByRole("link", { name: "Check the key of Brave Search" });
    expect(way).toHaveAttribute("href", "/?settings=web-search");
    expect(screen.getAllByRole("link")).toHaveLength(1);
    await expectAccessible(container);
  });
});
