/**
 * Open a footer item's pane, wherever the footer shows the item: in the bar or under More.
 *
 * The footer fits its items again whenever one of them gets wider, so an item can move into More, or back, between the
 * look and the touch. Then the element that was found stays hidden for good: look again, as a person would.
 */
const LOOK_MS = 2_000;

export async function openFooterPane(page, id, label, activate, within = 30_000) {
  const trigger = page.locator(`[data-footer-content="${id}"] button`).first();
  // A missing status item is still loading, not necessarily in More. Its hidden measurement host and More's
  // retained button are not actionable. Wait for either the item or its actual overflow path to be visible.
  const direct = trigger.filter({ visible: true });
  const more = page
    .locator(
      `footer:has([data-footer-part="${id}"][data-footer-hidden="overflow"]) [data-footer-content="@more"] button[aria-expanded="false"]`,
    )
    .filter({ visible: true });
  const opened = page.locator(`[data-footer-content="${id}"] button[aria-expanded="true"]`).first();
  const expanded = async () =>
    (await trigger.count()) > 0 && (await trigger.getAttribute("aria-expanded", { timeout: LOOK_MS })) === "true";
  const until = Date.now() + within;
  for (;;) {
    try {
      if (await expanded()) break;
      await direct.or(more).first().waitFor({ timeout: LOOK_MS });
      if (!(await direct.count())) await more[activate]({ timeout: LOOK_MS });
      await direct[activate]({ timeout: LOOK_MS });
      // The page may answer after the touch returns. A second touch would then close the pane that the first one opened.
      await opened.waitFor({ state: "attached", timeout: LOOK_MS });
      break;
    } catch (error) {
      if (error.name !== "TimeoutError" || Date.now() > until) throw error;
    }
  }
  const pane = page.getByRole("region", { name: label, exact: true });
  await pane.waitFor();
  return pane;
}
