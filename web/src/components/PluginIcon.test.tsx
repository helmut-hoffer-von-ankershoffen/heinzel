import { fireEvent, render, screen } from "@testing-library/react";
import { Video } from "lucide-react";
import { describe, expect, it } from "vitest";
import { FooterItem } from "@/components/FooterItem";
import { ownIcon } from "@/components/PluginIcon";

const SRC = `/plugin-icons/artful/media/${"a".repeat(64)}.svg`;

describe("a plugin's own icon", () => {
  it("is drawn as an image, the same component for the same file", () => {
    const Icon = ownIcon(SRC, Video);
    expect(ownIcon(SRC, Video)).toBe(Icon);
    const { container } = render(<Icon aria-hidden />);
    expect(container.querySelector("img")?.getAttribute("src")).toBe(SRC);
    expect(container.querySelector("svg")).toBeNull();
  });

  it("is never loaded from anywhere but the icon route", () => {
    for (const src of [null, undefined, "https://example.org/x.svg", "data:image/svg+xml,<svg/>", "/api/x.svg"])
      expect(ownIcon(src, Video)).toBe(Video);
  });

  it("gives the closed icon back when the file doesn't load", () => {
    const Icon = ownIcon(SRC, Video);
    const { container } = render(<Icon aria-hidden />);
    fireEvent.error(container.querySelector("img") as HTMLImageElement);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("marks a footer state that needs attention with a dot, since its colours stay", () => {
    const { container, rerender } = render(<FooterItem label="Media" state="warn" icon={ownIcon(SRC, Video)} />);
    expect(screen.getByRole("button", { name: /Media/ })).toBeTruthy();
    expect(container.querySelector("[data-state-dot]")).not.toBeNull();
    rerender(<FooterItem label="Media" state="ok" icon={ownIcon(SRC, Video)} />);
    expect(container.querySelector("[data-state-dot]")).toBeNull();
  });
});
