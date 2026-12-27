// Its birthday at the top, and its life folded below: each line with its time, and with the chat where there is one.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useLocation } from "react-router";
import { expect, it } from "vitest";
import { type Life, spanWords } from "@/heinzel/life";
import { renderPage, sessionId } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { BornAndHome, LifeLine } from "./LifeSoFar";

const BORN = {
  first: "2025-11-03",
  last: null,
  text: "Born",
  kind: "born",
  source: "hz's record 1",
  cursor: null,
} as const;
const LIFE: Life = {
  made_at: "2025-11-03T09:00:00Z",
  made_by: { session_id: "hz-2", name: "Nele" },
  entries: [
    BORN,
    { first: "2025-12-01", last: "2025-12-31", text: "Watered the plants", kind: "month", source: "p40", cursor: null },
    { first: "2026-01-05", last: null, text: "First job of its own", kind: "turn", source: "p52", cursor: "c52" },
  ],
};

function Where() {
  const { search, state } = useLocation();
  return <output>{JSON.stringify({ search, state })}</output>;
}

const NOWHERE = { status: 404, body: { detail: "Not Found" } };

function shown(life: object, home: object = NOWHERE) {
  const api = mockApi({ "/api/heinzel/life": life, "/api/heinzel/home": home });
  const page = renderPage(
    <>
      <BornAndHome sessionId={sessionId} />
      <LifeLine sessionId={sessionId} name="Helmi" />
      <Where />
    </>,
  );
  return { ...api, ...page };
}

it("says the birthday, and opens the chat at the message behind a line", async () => {
  const { container } = shown(LIFE);
  expect(await screen.findByText(/^Born on 3 November( 2025)?, made by Nele\.$/)).toBeVisible();
  const line = screen.getByRole("button", { name: "Helmi's life so far" });
  expect(line).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByText("Watered the plants")).toBeNull();
  await userEvent.click(line);
  expect(screen.getByText("Watered the plants")).toBeVisible();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: /^Open the chat at 5 January/ }));
  expect(JSON.parse(screen.getByRole("status").textContent ?? "")).toEqual({
    search: `?chat=${sessionId}`,
    state: { conversationJump: { sessionId, cursor: "c52" } },
  });
});

it("doesn't fold away a life that is only its birth, nor name who must not be named", async () => {
  shown({ ...LIFE, made_by: { session_id: "hz-2", name: "" }, entries: [BORN] });
  expect(await screen.findByText(/, made by another Heinzel\.$/)).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
});

const MINI = { computer: "Mac mini", kind: "Mac mini, 16 GB memory", town: null, since: LIFE.made_at };

it.each([
  ["it never moved", LIFE, MINI, /made by Nele\. Lives on Mac mini\.$/],
  [
    "it moved",
    LIFE,
    { ...MINI, town: "Larch", since: "2025-12-05T09:00:00Z" },
    /Lives on Mac mini in Larch since 5 December( 2025)?\.$/,
  ],
  ["only the home is known", NOWHERE, MINI, /^Lives on Mac mini\.$/],
])("says in the same line where it lives, when %s", async (_, life, home, words) => {
  shown(life, home);
  expect(await screen.findByText(words)).toBeVisible();
});

it("shows nothing while hz doesn't tell its life", async () => {
  const { calls } = shown(NOWHERE);
  await waitFor(() => expect(calls.length).toBeGreaterThan(0));
  expect(screen.queryByText(/^Born|^Lives/)).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

it("says a time as short as it can", () => {
  const today = "2026-12-26";
  expect(spanWords({ first: "2026-11-03", kind: "day" }, today)).toBe("3 November");
  expect(spanWords({ first: "2025-11-03", kind: "born" }, today)).toBe("3 November 2025");
  expect(spanWords({ first: "2026-11-02", last: "2026-11-08", kind: "week" }, today)).toMatch(/^2\s?–\s?8 November$/);
  expect(spanWords({ first: "2026-11-01", last: "2026-11-30", kind: "month" }, today)).toBe("November");
});
