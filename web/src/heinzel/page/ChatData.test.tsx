// What a Heinzel may read in the chat, on its page (ADR 0193): since when, a way to take it back, and what it went without.
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { SchemaDataRights } from "@/api/client";
import { dataRights } from "@/test/dataRights";
import { posted, renderPage, sessionId } from "@/test/heinzelPage";
import { expectAccessible, mockApi } from "@/test/render";
import { ChatData } from "./ChatData";

const allowed = [
  { kind: "work-items" as const, since: "2026-03-04T09:30:00Z" },
  { kind: "calendar" as const, since: "2026-03-05T09:30:00Z" },
];
const page = (rights: Partial<SchemaDataRights>, answers: Record<string, unknown> = {}) => {
  const { calls } = mockApi({ ...dataRights(sessionId, rights), ...answers });
  return { calls, ...renderPage(<ChatData sessionId={sessionId} name="Helmi" />) };
};

it("shows each kind it may always read with since when, and takes back the one you press", async () => {
  let now = allowed;
  const { calls, container } = page(
    {},
    {
      "/api/heinzel/data-rights": () => ({
        session_id: sessionId,
        ai: null,
        allowed: now,
        hours: [],
        questions: [],
        missed: [],
        kept_in: null,
      }),
      "/api/heinzel/take-back-data": () => {
        now = allowed.slice(1);
        return Response.json(null);
      },
    },
  );
  const row = (await screen.findByText("Work items")).closest("li") as HTMLElement;
  expect(row).toHaveTextContent(/Always, since .*Mar.*\d{2}:\d{2}/);
  await expectAccessible(container);
  await userEvent.setup().click(within(row).getByRole("button", { name: "Take back: work items" }));
  await waitFor(() => expect(row).not.toBeInTheDocument());
  expect(screen.getByRole("status")).toHaveTextContent(
    "Taken back. What Helmi read before stays in your conversation.",
  );
  expect(screen.getByRole("heading", { name: "In the chat" })).toHaveFocus();
  expect(screen.getByText("Calendar")).toBeInTheDocument();
  const [taken] = posted(calls, "/take-back-data");
  expect(await taken?.json()).toEqual({ session_id: sessionId, kind: "work-items" });
});

it("shows an hour with the time it ends, and takes it back like an Always", async () => {
  const { calls } = page(
    { hours: [{ kind: "mail", until: "2026-03-04T16:52:00Z" }] },
    { "/api/heinzel/take-back-data": () => Response.json(null) },
  );
  const row = (await screen.findByText("Mail")).closest("li") as HTMLElement;
  expect(row).toHaveTextContent(/In this chat until .*\d{2}:\d{2}/);
  await userEvent.setup().click(within(row).getByRole("button", { name: "Take back: mail" }));
  await waitFor(() => expect(posted(calls, "/take-back-data")).toHaveLength(1));
});

it("keeps the row and says so when it could not be taken back", async () => {
  page({ allowed }, { "/api/heinzel/take-back-data": () => ({ status: 500, body: { error: "disk" } }) });
  await userEvent.setup().click(await screen.findByRole("button", { name: "Take back: calendar" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not taken back. Try again.");
  expect(screen.getByText("Calendar")).toBeInTheDocument();
});

it("says that it may read nothing yet, and what it went without while nobody was there", async () => {
  page({ missed: [{ kind: "mail", at: "2026-03-04T06:00:00Z" }] });
  expect(await screen.findByText("Helmi asks you first, every time.")).toBeInTheDocument();
  expect(screen.getByText(/: it went without your mail, because nobody was there to ask\.$/)).toBeInTheDocument();
});

it("says when it left out a tool so that nothing it read gets out", async () => {
  page({ allowed, kept_in: "2026-03-04T06:00:00Z" });
  const said = await screen.findByText(/: it left out a web page or another tool, because it had read your data/);
  expect(said).toHaveTextContent(/^.*Mar.*\d{2}:\d{2}.* and nobody was there\.$/);
});

it("claims nothing when it can't be read", async () => {
  page({}, { "/api/heinzel/data-rights": () => ({ status: 500, body: { error: "disk" } }) });
  expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load what it may read.");
  expect(screen.queryByText(/^Helmi asks you first/)).not.toBeInTheDocument();
});
