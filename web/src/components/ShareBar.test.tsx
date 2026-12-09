import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { expectAccessible } from "@/test/render";
import { fillOf, ShareBar, type ShareData } from "./ShareBar";

const shares: ShareData = {
  summary: "Share of CPU time: github 61%, mail 13%, 3 others 26%",
  segments: [
    { label: "github", share: 0.61, detail: "heinzel-github" },
    { label: "mail", share: 0.13, detail: "connector" },
    { label: "3 others", share: 0.26, detail: null },
  ],
};

it("draws one image named by the summary, a part per segment, and a legend with every word and percent", async () => {
  const { container } = render(<ShareBar shares={shares} />);
  const bar = screen.getByRole("img", { name: shares.summary });
  expect(bar.querySelectorAll("[data-share-segment]")).toHaveLength(3);
  expect((bar.firstElementChild as HTMLElement).style.flex).toBe("0.61 1 0px");
  for (const text of ["github", "heinzel-github", "61%", "mail", "13%", "3 others", "26%"])
    expect(screen.getByText(text)).toBeInTheDocument();
  await expectAccessible(container);
});

it("colours parts in order from the series, the folded rest and a sixth part neutral", () => {
  const part = (label: string) => ({ label, share: 0.1, detail: null });
  expect(fillOf(part("a"), 0)).toBe("bg-series-1");
  expect(fillOf(part("e"), 4)).toBe("bg-series-5");
  expect(fillOf(part("f"), 5)).toBe("bg-muted-foreground/45");
  expect(fillOf(part("3 others"), 1)).toBe("bg-muted-foreground/45");
});

it("shows a part under one percent as less than 1%", () => {
  render(<ShareBar shares={{ summary: "s", segments: [{ label: "tiny", share: 0.002, detail: null }] }} />);
  expect(screen.getByText("<1%")).toBeInTheDocument();
});

it("shows a long name whole, wrapping instead of cutting it, with the whole name in its tooltip", () => {
  const name = "hz modules.system.daemon";
  render(<ShareBar shares={{ summary: "s", segments: [{ label: name, share: 0.64, detail: "internal" }] }} />);
  const label = screen.getByText(name);
  expect(label).toHaveAttribute("title", name);
  // `truncate` cut names at one line even with room to spare; the name may wrap onto a second line instead.
  expect(label).not.toHaveClass("truncate");
  expect(label).toHaveClass("line-clamp-2");
});
