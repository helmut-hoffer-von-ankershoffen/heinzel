import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { different } from "./different";
import { GoesBy } from "./GoesBy";
import type { All, Row } from "./list";
import { Noticed } from "./Noticed";

const session = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const shop = "/Users/mira/shop";

const thing = (kind: Row["kind"], more: Partial<Row> = {}): Row => ({
  kind,
  name: "",
  folder: "",
  folder_name: "",
  path: "",
  named_in: "",
  letters: 0,
  number: null,
  at: null,
  by: "unknown",
  by_name: "",
  state: "on",
  why: "",
  same_as: "",
  outside: false,
  goes_on: false,
  last: "unknown",
  changed: false,
  ref: null,
  digest: "",
  ...more,
});
const file = (path: string, more: Partial<Row> = {}) =>
  thing("file", {
    name: path.split("/").at(-1) ?? "",
    folder: shop,
    folder_name: "shop",
    path,
    letters: 4000,
    at: "2026-12-26T09:00:00Z",
    last: "yes",
    digest: "a".repeat(24),
    ref: `instructions:${path}`,
    ...more,
  });
const own = [
  thing("profile", { state: "none" }),
  thing("rules", { by: "hz", ref: "rules" }),
  thing("role", { letters: 200, by: "you", at: "2026-12-20T09:00:00Z", ref: "role", changed: true }),
  thing("learned", { state: "none" }),
  thing("skills", { number: 2 }),
];
const all = (files: Row[], more: Partial<All> = {}): All => ({
  session_id: session,
  turn_id: "turn-1",
  recorded: true,
  folders: 1,
  whole: true,
  closed: [],
  rows: [...own, ...files],
  ...more,
});

const Where = () => <output data-testid="where">{useLocation().pathname}</output>;

function shown(
  first: All | null,
  texts = { before: "Use tabs.\nTest it.", after: "Use tabs.\nSkip the tests." },
  instead?: ReactNode,
) {
  let now = first;
  const changed = (path: string, more: Partial<Row>) => {
    if (now) now = { ...now, rows: now.rows.map((row) => (row.path === path ? { ...row, ...more } : row)) };
    return now;
  };
  const api = mockApi({
    ...(first ? { "/api/heinzel/goes-by": () => now } : {}),
    "/api/heinzel/instructions-changes": () => ({
      session_id: session,
      folder: shop,
      path: "AGENTS.md",
      digest: "b".repeat(24),
      waits: now?.rows.some(({ state }) => state === "waits") ?? false,
      ...texts,
    }),
    "/api/heinzel/context-text": (request: Request) => {
      const ref = new URL(request.url).searchParams.get("ref") ?? "";
      const [what, name] = ref.split(":");
      const more = name ? { name, place: "shop", text: texts.after } : { name: null, place: null, text: "Be brief." };
      return {
        ...{ ref, what, form: "markdown", raw: "", fields: [], entries: [], kept: "today", letters: 9, tokens: 3 },
        ...{ at: null, on_demand: false, hidden: false, whole: true, id: null, seq: null, can: null },
        ...more,
      };
    },
    "/api/heinzel/instructions-switch": async (request: Request) => {
      const { path, on } = await request.clone().json();
      return changed(path, { state: on ? "on" : "off" });
    },
    "/api/heinzel/instructions-yes": async (request: Request) =>
      changed((await request.clone().json()).path, { state: "on" }),
  });
  const sent = (end: string) =>
    api.calls
      .findLast(({ url }) => url.endsWith(end))
      ?.clone()
      .json();
  const openRow = vi.fn();
  const view = render(
    <MemoryRouter>
      <Providers client={queryClient()}>
        {instead ?? (
          <GoesBy sessionId={session} name="Pip" newest="m-1" leave={(go) => go} opened={false} openRow={openRow} />
        )}
        <Where />
      </Providers>
    </MemoryRouter>,
  );
  return { sent, openRow, ...view };
}

it("lists all of it in the order it counts, and says in words how each file stands", async () => {
  const { container } = shown(
    all([
      file("AGENTS.md"),
      file("CLAUDE.md", { state: "not-taken", why: "same-as", same_as: "AGENTS.md", ref: null }),
      file("web/AGENTS.md", { last: "no", by: "heinzel", by_name: "Nele" }),
      file("api/AGENTS.md", { last: "part" }),
      file("docs/AGENTS.md", { last: "unknown" }),
      file("old/AGENTS.md", { changed: true }),
      file("../mine.md", { state: "not-taken", why: "link-out", named_in: "CLAUDE.md", ref: null }),
    ]),
  );
  expect(await screen.findByText("What you say in the chat comes before all of this.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "What Pip goes by" })).toBeInTheDocument();
  const [first, second] = screen.getAllByRole("list");
  expect(
    within(first as HTMLElement)
      .getAllByRole("listitem")
      .map((one) => one.textContent),
  ).toEqual([
    "Your profileNothing yet. Write how you like things",
    expect.stringMatching(/^hz’s rules/),
    expect.stringMatching(/^What Pip is there for.* · changed .* · the last answer had another text$/),
    "What Pip learnedNothing yet",
    "Skills2 skills",
  ]);
  const rows = within(second as HTMLElement)
    .getAllByRole("listitem")
    .map((one) => one.textContent);
  expect(rows[0]).toMatch(/^AGENTS\.md.*about 2 pages|^AGENTS\.md/);
  expect(rows[0]).toContain("by you or another program · in the last answer");
  expect(rows[1]).toBe("CLAUDE.mdSays the same as AGENTS.md, so it counts once.");
  expect(rows[2]).toContain("by Nele · not needed in the last answer");
  expect(rows[3]).toContain("only a part of it in the last answer");
  expect(rows[4]).toContain("not recorded");
  expect(rows[5]).toContain("the last answer had another text");
  expect(rows[6]).toBe("../mine.mdNot taken: it lies outside of this folder. Named in CLAUDE.md.");
  await expectAccessible(container);
});

it("switches a file off and on again", async () => {
  const { sent } = shown(all([file("AGENTS.md")]));
  const press = await screen.findByRole("switch", { name: "AGENTS.md Pip goes by this" });
  expect(press).toBeChecked();
  await userEvent.click(press);
  await waitFor(() => expect(press).not.toBeChecked());
  expect(await sent("/instructions-switch")).toEqual({
    session_id: session,
    folder: shop,
    path: "AGENTS.md",
    on: false,
  });
  expect(screen.getByText(/· off$/)).toBeInTheDocument();
});

it("reads a file word for word, shows what is different, and leads back to its row", async () => {
  const { container } = shown(all([file("AGENTS.md"), file("web/AGENTS.md")]));
  await userEvent.click(await screen.findByRole("button", { name: /^web\/AGENTS\.md/ }));
  const text = within(await screen.findByRole("region", { name: "web/AGENTS.md" }));
  expect(text.getByText(/Skip the tests\./)).toBeInTheDocument();
  expect(text.getByText("From the folder “shop”. hz gives it to Pip once it works in there.")).toBeInTheDocument();
  expect(container.querySelector("del")).toBeNull();
  await userEvent.click(await text.findByRole("button", { name: "See what changed" }));
  expect(container.querySelector("del")).toHaveTextContent("Gone:Test it.");
  expect(container.querySelector("ins")).toHaveTextContent("New:Skip the tests.");
  await expectAccessible(container);
  await userEvent.keyboard("{Escape}");
  expect(await screen.findByRole("button", { name: /^web\/AGENTS\.md/ })).toHaveFocus();
});

it("reads hz’s rules in the same place", async () => {
  shown(all([]));
  await userEvent.click(await screen.findByRole("button", { name: /^hz’s rules/ }));
  expect(await screen.findByText("Be brief.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "See what changed" })).not.toBeInTheDocument();
});

it("asks about a file that a Heinzel changed, and says yes to the very text that was seen", async () => {
  const waits = file("AGENTS.md", { state: "waits", by: "heinzel", by_name: "Nele", goes_on: true });
  const { sent, container } = shown(all([waits]));
  const asks = "Nele changed AGENTS.md. It counts once you say yes. Until then Pip goes by the text from before.";
  expect(await screen.findByText(asks)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "See what changed" }));
  const text = within(await screen.findByRole("region", { name: "AGENTS.md" }));
  await waitFor(() => expect(container.querySelector("ins")).toHaveTextContent("New:Skip the tests."));
  await userEvent.click(text.getByRole("button", { name: "Yes, AGENTS.md counts" }));
  await waitFor(async () => expect((await sent("/instructions-yes"))?.digest).toBe("a".repeat(24)));
  await waitFor(() => expect(screen.queryByText(asks)).not.toBeInTheDocument());
});

it("asks below the answer that met it first, once, until there is a yes", async () => {
  const waits = file("AGENTS.md", { state: "waits", by: "heinzel", by_name: "Nele", goes_on: true });
  const other = file("web/AGENTS.md", { state: "waits", digest: "c".repeat(24) });
  shown(
    all([waits, other]),
    undefined,
    <Noticed sessionId={session} noticed={["a".repeat(24), "d".repeat(24)]} newest="m-1" />,
  );
  expect(await screen.findByText("Nele changed AGENTS.md in shop. It counts once you say yes.")).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(1);
  await userEvent.click(screen.getByRole("button", { name: "See what changed" }));
  expect(await screen.findByText("Skip the tests.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Yes, AGENTS.md counts" }));
  await waitFor(() => expect(screen.queryByRole("listitem")).not.toBeInTheDocument());
});

it("says of a file from outside what it is, and has nothing to compare", async () => {
  shown(all([file("AGENTS.md", { state: "waits", outside: true })]), { before: "", after: "Use tabs." });
  expect(await screen.findByText("AGENTS.md came from outside. It counts once you say yes.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Read it" }));
  expect(await screen.findByText("Use tabs.")).toBeInTheDocument();
  const reading = within(screen.getByRole("region", { name: "AGENTS.md" }));
  expect(reading.getByRole("button", { name: "Yes, AGENTS.md counts" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "See what changed" })).not.toBeInTheDocument();
});

it("says so where hz can't tell who changed a file", async () => {
  shown(all([file("AGENTS.md", { state: "waits" })]));
  const asks = "hz can’t tell who changed AGENTS.md. It counts once you say yes.";
  expect(await screen.findByText(asks)).toBeInTheDocument();
});

it.each([
  ["no file", all([]), "No instruction files. Put an AGENTS.md into a folder you gave Pip, and it goes by it."],
  ["no folder", all([], { folders: 0 }), /^Pip has no folder\. Give it one with the plus/],
  ["a folder that is gone", all([], { closed: [{ name: "shop", why: "It is not there." }] }), "shop: It is not there."],
])("says what is so with %s", async (_what, found, says) => {
  shown(found);
  expect(await screen.findByText(says)).toBeInTheDocument();
});

it("never says there is none when it could not be read", async () => {
  shown(null);
  expect(await screen.findByRole("alert")).toHaveTextContent("What Pip goes by can’t be read now.");
  expect(screen.queryByText(/No instruction files/)).not.toBeInTheDocument();
});

it("leads to the profile", async () => {
  shown(all([]));
  await userEvent.click(await screen.findByRole("button", { name: /^Your profile/ }));
  expect(screen.getByTestId("where")).toHaveTextContent("/profile");
});

it("finds the changed lines, and leaves out what is far from them", () => {
  const lines = Array.from({ length: 40 }, (_, at) => `line ${at}`);
  const after = lines.map((line, at) => (at === 20 ? "another" : line));
  expect(different(lines.join("\n"), after.join("\n"))).toEqual([
    { kind: "left-out" },
    { kind: "same", lines: ["line 18", "line 19"] },
    { kind: "gone", lines: ["line 20"] },
    { kind: "new", lines: ["another"] },
    { kind: "same", lines: ["line 21", "line 22"] },
    { kind: "left-out" },
  ]);
  expect(different("a\nb", "a\nb")).toEqual([]);
  expect(different("", "a")).toEqual([{ kind: "new", lines: ["a"] }]);
});
