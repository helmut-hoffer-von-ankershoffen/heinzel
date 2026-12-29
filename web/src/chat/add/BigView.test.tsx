import { QueryClientProvider } from "@tanstack/react-query";
import { createEvent, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
  const onClose = vi.fn();
  render(
    <QueryClientProvider client={queryClient()}>
      <MemoryRouter>
        <BigView sessionId="hz-1" thing={thing} opener={{ current: null }} onClose={onClose} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return onClose;
}

it("shows a Markdown file with its headings, its drawn diagrams, and the facts of its head line by line", async () => {
  open("Plan.md");
  expect(await screen.findByRole("heading", { name: "The plan" })).toBeVisible();
  await waitFor(() => expect(document.querySelector("[data-diagram=drawn] img")).not.toBeNull());
  expect(document.querySelector("pre")?.textContent).toBe("type: plan\nstatus: open");
});

it("stays open when Escape closes the large view of a diagram in it", async () => {
  const onClose = open("Plan.md");
  const [enlarge] = await screen.findAllByRole("button", { name: "Enlarge: Diagram" });
  fireEvent.click(enlarge as HTMLElement);
  const large = screen.getByRole("dialog", { name: "Diagram" });
  const pressed = createEvent("cancel", large, { cancelable: true }); // Escape, as a browser says it
  fireEvent(large, pressed);
  expect(pressed.defaultPrevented).toBe(true);
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Diagram" })).toBeNull());
  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByRole("dialog", { name: "Plan.md" })).toBeVisible();
});

it("shows any other text as it is written", async () => {
  open("plan.txt");
  await waitFor(() => expect(document.querySelector("pre")?.textContent).toBe(TEXT));
  expect(document.querySelector("[data-diagram]")).toBeNull();
});
