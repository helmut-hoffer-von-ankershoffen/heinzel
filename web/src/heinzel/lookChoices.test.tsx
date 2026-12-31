import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Swatches } from "@/heinzel/lookChoices";

/** A colour choice the test owns, as the draft holds one. */
function Picker() {
  const [value, setValue] = useState<"teal" | "blue" | null>("teal");
  return (
    <Swatches label="Hat colour" palette={{ teal: "#0f766e", blue: "#1d4ed8" }} value={value} onChange={setValue} />
  );
}

describe("colour swatches", () => {
  it("let quick colour changes reach the palette without double-tap zoom", () => {
    render(<Picker />);
    for (const swatch of screen.getAllByRole("radio")) expect(swatch).toHaveClass("touch-manipulation");
  });

  it("are one radio group: one tab stop, arrow keys, Home and End choose and move the focus", () => {
    render(<Picker />);
    const group = screen.getByRole("radiogroup", { name: "Hat colour" });
    const [theme, teal, blue] = within(group).getAllByRole("radio");
    expect([theme, teal, blue].map((radio) => radio?.getAttribute("tabindex"))).toEqual(["-1", "0", "-1"]);
    teal?.focus();
    fireEvent.keyDown(teal as HTMLElement, { key: "ArrowRight" });
    expect(blue).toHaveAttribute("aria-checked", "true");
    expect(blue).toHaveFocus();
    expect(blue).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(blue as HTMLElement, { key: "ArrowDown" });
    expect(theme).toHaveAttribute("aria-checked", "true");
    expect(theme).toHaveFocus();
    fireEvent.keyDown(theme as HTMLElement, { key: "End" });
    expect(blue).toHaveFocus();
    fireEvent.keyDown(blue as HTMLElement, { key: "Home" });
    expect(theme).toHaveAttribute("aria-checked", "true");
    fireEvent.keyDown(theme as HTMLElement, { key: "ArrowLeft" });
    expect(blue).toHaveAttribute("aria-checked", "true");
  });
});
