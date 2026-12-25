// The footer pane structure every pane test asserts (design/README.md, "Actions"): content, then one divider
// and one bottom row of action buttons, and no button or link anywhere else in the pane.
import { within } from "@testing-library/react";
import { expect } from "vitest";
import { footerPaneProblems, paneStructureProblems } from "@/components/FooterItem";
import { assertActionStructure } from "@/components/PaneActions";
import { expectAccessible } from "./render";

/** The pane's actions row, by role and name; null when the pane has no action. */
export function paneActions(pane: HTMLElement): HTMLElement | null {
  return within(pane).queryByRole("group", { name: "Actions" });
}

export function expectPaneStructure(pane: HTMLElement) {
  // A footer pane also keeps its one row in the frame and underlines nothing.
  const footer = pane.closest("[data-footer-pane]") ?? pane.querySelector("[data-footer-pane]");
  expect((footer ? footerPaneProblems : paneStructureProblems)(pane)).toEqual([]);
  const row = paneActions(pane);
  if (!row) return;
  // The divider is the row's own top border, so nothing can sit between the content and it.
  expect(row.className).toMatch(/\bborder-t\b/);
  for (const button of within(row).queryAllByRole("button"))
    expect(button.textContent?.trim() || button.getAttribute("aria-label")).toBeTruthy();
}

/** The structure plus axe's WCAG A/AA rules on the open pane. */
export async function expectPane(pane: HTMLElement) {
  expectPaneStructure(pane);
  await expectAccessible(pane);
}

/**
 * A pane's row matches its README "Examples" row (design/README.md, "Actions"; 43q): the lead with its words,
 * outlined (rust is a state, never an action's fill), then the others in order, every action a 44px target on touch,
 * and the structure check clean. In a footer pane the others show their words too (jsdom has room for all of them);
 * elsewhere they are named icons.
 */
export function expectReadmeRow(pane: HTMLElement, lead: string, others: string[]) {
  const footer = Boolean(pane.closest("[data-footer-pane]") ?? pane.querySelector("[data-footer-pane]"));
  const row = paneActions(pane);
  expect(row).not.toBeNull();
  const actions = [...(row as HTMLElement).querySelectorAll<HTMLElement>("[data-pane-action]")];
  const names = actions.map((action) => action.getAttribute("aria-label") ?? action.textContent?.trim());
  expect(names).toEqual([lead, ...others]);
  const [first, ...rest] = actions;
  expect(first).toHaveAttribute("data-pane-action", "text");
  expect(first).toHaveTextContent(lead);
  for (const action of actions) {
    expect(action.className).not.toMatch(/\bbg-primary\b/);
    expect(action.className).toMatch(/pointer-coarse:h-11/);
  }
  for (const [index, words] of others.entries())
    if (footer) {
      expect(rest[index]).toHaveAttribute("data-pane-action", "text");
      expect(rest[index]).toHaveTextContent(words);
    }
  for (const icon of footer ? [] : rest) {
    expect(icon).toHaveAttribute("data-pane-action", "icon");
    expect(icon).toHaveAttribute("title");
    expect(icon.className).toMatch(/pointer-coarse:w-11/);
  }
  expect(() => assertActionStructure(pane)).not.toThrow();
}
