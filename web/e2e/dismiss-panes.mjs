/** Every open footer pane, and the More list: an item's own pane lies on the list that holds it. */
const openPanes = () => {
  const found = new Set(document.querySelectorAll("[data-footer-pane]"));
  for (const control of document.querySelectorAll("footer [aria-controls]")) {
    const pane = document.getElementById(control.getAttribute("aria-controls"));
    if (pane) found.add(pane.querySelector("[data-footer-pane]") ?? pane);
  }
  return [...found].filter((pane) => pane.checkVisibility({ visibilityProperty: true })).length;
};

/** Close them as a person does: each Escape closes the one opened last, wherever the focus is. */
export async function dismissFooterPanes(page) {
  for (let attempt = 0; attempt < 8; attempt++) {
    const open = await page.evaluate(openPanes);
    if (!open) return;
    await page.keyboard.press("Escape");
    await page.waitForFunction(`(${openPanes})() < ${open}`, undefined, { timeout: 5000 });
  }
  throw new Error("Escape did not close every footer pane");
}
