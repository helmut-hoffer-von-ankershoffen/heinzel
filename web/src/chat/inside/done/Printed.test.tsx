// What a command prints is read from its end: where the box of it stands while it grows, and once it is over.
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { Printed } from "./Printed";

const LINE = 10;
const VIEW = 100;
/** How many px of the talk lie above the box, and how high the talk is. */
const [ABOVE, TALK] = [40, 100];
const client = queryClient();
let top = 0;
let scrolled = 0;
const lines = (node: Element) => (node.textContent ?? "").split("\n").length;
const sizes: Record<string, PropertyDescriptor> = {
  scrollHeight: {
    get(this: Element) {
      return lines(this) * LINE;
    },
  },
  clientHeight: { get: () => VIEW },
  offsetHeight: {
    get(this: Element) {
      return Math.min(VIEW, lines(this) * LINE);
    },
  },
  scrollTop: {
    get(this: Element) {
      return this.matches("section") ? Math.min(top, Math.max(0, lines(this) * LINE - VIEW)) : scrolled;
    },
    set(this: Element, to: number) {
      if (this.matches("section")) top = to;
      else scrolled = to;
    },
  },
  getBoundingClientRect: {
    value(this: HTMLElement) {
      if (this.dataset.conversation !== undefined) return new DOMRect(0, 0, 390, TALK);
      return new DOMRect(0, ABOVE - scrolled, 390, this.offsetHeight);
    },
  },
};
const before = new Map<string, PropertyDescriptor | undefined>();
beforeEach(() => {
  [top, scrolled] = [0, 0];
  for (const [name, how] of Object.entries(sizes)) {
    before.set(name, Object.getOwnPropertyDescriptor(HTMLElement.prototype, name));
    Object.defineProperty(HTMLElement.prototype, name, { ...how, configurable: true });
  }
});
afterEach(() => {
  cleanup();
  for (const [name, how] of before) {
    if (how) Object.defineProperty(HTMLElement.prototype, name, how);
    else Reflect.deleteProperty(HTMLElement.prototype, name);
  }
});

const rows = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, at) => `row ${from + at}`).join("\n");
type Read = Parameters<typeof Printed>[0]["read"];
/** What was read of a command; each text is a piece of its output, the newest first. */
const read = (texts: string[], running: boolean) =>
  ({
    data: { pages: texts.map((text) => ({ opened: { line: "build it", text, running, whole: true } })) },
    hasNextPage: false,
  }) as unknown as Read;
const shown = (texts: string[], running = true) => (
  <Providers client={client}>
    <div data-conversation="">
      <Printed read={read(texts, running)} />
    </div>
  </Providers>
);
const box = () => screen.getByRole("region", { name: "What it printed" });
/** The rows that can be seen in the box. */
const seen = () => (box().textContent ?? "").split("\n").slice(box().scrollTop / LINE, (box().scrollTop + VIEW) / LINE);
const scroll = (to: number) =>
  act(() => {
    box().scrollTop = to;
    box().dispatchEvent(new Event("scroll"));
  });

it("shows the newest line of a command that runs, also after more lines than the box holds", () => {
  const { rerender } = render(shown([rows(1, 8)]));
  expect(seen().at(-1)).toBe("row 8");
  for (const now of [25, 68]) {
    rerender(shown([rows(1, now)]));
    expect(seen().at(-1)).toBe(`row ${now}`);
  }
  rerender(shown([rows(1, 70)], false));
  expect(seen().at(-1)).toBe("row 70");
});

it("leaves whoever scrolled up in it there, and goes along again from its end", () => {
  const { rerender } = render(shown([rows(1, 40)]));
  scroll(120);
  rerender(shown([rows(1, 60)]));
  expect(seen()[0]).toBe("row 13");
  scroll(500);
  rerender(shown([rows(1, 80)]));
  expect(seen().at(-1)).toBe("row 80");
});

it("opens what a finished command printed at its end, where an error stands", () => {
  render(shown([rows(1, 50)], false));
  expect(seen().at(-1)).toBe("row 50");
});

it("shows earlier lines above the one that was the first when they are asked for", () => {
  const { rerender } = render(shown([rows(51, 90)], false));
  rerender(shown([rows(51, 90), rows(1, 50)], false));
  expect(seen()).toContain("row 50");
  expect(seen()).toContain("row 51");
});

it("keeps the lower edge of the box in view while it gets taller, for whoever saw it", () => {
  const { rerender } = render(shown([rows(1, 2)]));
  expect(scrolled).toBe(0);
  rerender(shown([rows(1, 9)]));
  expect(scrolled).toBeGreaterThan(0);
  const stands = scrolled;
  rerender(shown([rows(1, 68)]));
  rerender(shown([rows(1, 90)]));
  expect(scrolled - stands).toBeLessThanOrEqual(2 * LINE); // it is as tall as it gets
});

it("does not move the talk for whoever does not see the lower edge", () => {
  const { rerender } = render(shown([rows(1, 7)]));
  rerender(shown([rows(1, 9)]));
  expect(scrolled).toBe(0);
});
