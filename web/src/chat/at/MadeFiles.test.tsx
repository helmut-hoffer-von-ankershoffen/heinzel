// The files of an answer: each says what became of it, is saved as it was made, and is undone with one press.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import type { SchemaMadeFile } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible } from "@/test/render";
import { MadeFiles } from "./MadeFiles";

const thing = { id: "f-222222", kind: "table" as const, name: "prices.csv", bytes: 900, says: "", preview: "" };
const prices: SchemaMadeFile = {
  ...{
    id: "7-0",
    name: "prices.csv",
    where: "Files",
    what: "changed",
    can_undo: true,
    undone: false,
    version: 1,
    versions: [],
  },
  thing: { ...thing, sent: false, here: true, change: false },
};
const show = (made: SchemaMadeFile[]) =>
  render(
    <MemoryRouter>
      <Providers client={queryClient()}>
        <MadeFiles sessionId="hz-01ARZ3NDEKTSV4RRFFQ69G5FAV" made={made} />
      </Providers>
    </MemoryRouter>,
  );

it("saves the file and brings back what it was", async () => {
  const user = userEvent.setup();
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request) => {
      calls.push(`${input.method} ${new URL(input.url).pathname}`);
      return Response.json(
        input.method === "POST" ? { ...prices, undone: true } : { name: "prices.csv", content: btoa("oil;3") },
      );
    }),
  );
  let saved: Blob | undefined;
  vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => {
    saved = blob as Blob;
    return "blob:x";
  });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  show([prices]);
  expect(screen.getByText("changed, Files")).toBeInTheDocument();
  await expectAccessible(document.body);
  await user.click(screen.getByRole("button", { name: "Save prices.csv" }));
  await waitFor(() => expect(click).toHaveBeenCalledOnce());
  expect(saved?.size).toBe(5);
  await user.click(screen.getByRole("button", { name: /^Undo/ }));
  expect(await screen.findByText("as it was before, Files")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
  expect(calls).toEqual(["GET /api/heinzel/made-file", "POST /api/heinzel/made-undo"]);
});

it("offers nothing that is not there: no Undo for a new file, no Save for a removed one", () => {
  show([
    { ...prices, id: "1-0", name: "new.csv", what: "made", can_undo: false },
    { ...prices, id: "1-1", name: "old.csv", what: "removed", thing: null },
  ]);
  expect(screen.getAllByRole("button").map((each) => each.getAttribute("aria-label"))).toEqual([
    "Look at new.csv",
    "Save new.csv",
    "Undo: old.csv as it was before this answer",
  ]);
});

it("says the version and goes back to an earlier one", async () => {
  const user = userEvent.setup();
  const bodies: unknown[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request) => {
      bodies.push(await input.json());
      return Response.json({ id: "5-0", number: 1, at: "2026-12-24T09:05:00Z", now: true });
    }),
  );
  const versions = [
    { id: "7-0", number: 2, at: "2026-12-25T09:05:00Z", now: true },
    { id: "5-0", number: 1, at: "2026-12-24T09:05:00Z", now: false },
  ];
  show([{ ...prices, version: 2, versions }]);
  expect(screen.getByText("changed, version 2, Files")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Earlier versions of prices.csv" }));
  expect(screen.getAllByRole("listitem").at(-2)).toHaveTextContent("is there now");
  await expectAccessible(document.body);
  await user.click(screen.getByRole("button", { name: "Go back to version 1 of prices.csv" }));
  await waitFor(() => expect(bodies).toEqual([{ session_id: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", made: "5-0" }]));
});
