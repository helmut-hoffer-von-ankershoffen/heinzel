import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it, vi } from "vitest";
import { queryClient } from "@/app/providers";
import BigView from "./BigView";
import { viewThing } from "./server";
import type { Thing } from "./types";

vi.mock("./server", async (original) => ({
  ...(await original<typeof import("./server")>()),
  viewThing: vi.fn(),
}));
vi.mock("@/components/diagram/draw", async (original) => ({
  ...(await original<typeof import("@/components/diagram/draw")>()),
  known: () => null,
  draw: () => Promise.resolve({ svg: '<svg viewBox="0 0 9 9"/>', width: 9, height: 9, title: "", about: "" }),
}));

const TEXT = "---\ntype: plan\nstatus: open\n---\n# The plan\n\n```mermaid\nflowchart TD\n  A --> B\n```\n";

beforeEach(() => {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(424);
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true;
  };
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false;
  };
});

function open(name: string) {
  vi.mocked(viewThing).mockResolvedValue({ text: TEXT, pages: 1 } as Awaited<ReturnType<typeof viewThing>>);
  const thing = { id: "f1", name, kind: "file", bytes: TEXT.length } as unknown as Thing;
  render(
    <QueryClientProvider client={queryClient()}>
      <MemoryRouter>
        <BigView sessionId="hz-1" thing={thing} opener={{ current: null }} onClose={() => {}} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

it("shows a Markdown file with its headings, its drawn diagrams, and the facts of its head line by line", async () => {
  open("Plan.md");
  expect(await screen.findByRole("heading", { name: "The plan" })).toBeVisible();
  await waitFor(() => expect(document.querySelector("[data-diagram=drawn] img")).not.toBeNull());
  expect(document.querySelector("pre")?.textContent).toBe("type: plan\nstatus: open");
});

it("shows any other text as it is written", async () => {
  open("plan.txt");
  await waitFor(() => expect(document.querySelector("pre")?.textContent).toBe(TEXT));
  expect(document.querySelector("[data-diagram]")).toBeNull();
});
