// The app's navigation at any width: a drawer opened from the bottom bar on a phone (under 480 px) and in the phone
// app, else a rail that expands. A check asks for "the navigation" and gets the form its width has.

const DRAWER = "dialog.mobile-navigation";

/** Whether this window has the drawer; waits until the shell shows one form or the other. */
export async function hasDrawer(page) {
  const opener = page.getByRole("button", { name: /^Open navigation/ });
  await opener
    .or(page.getByRole("button", { name: /^(Expand|Collapse) navigation$/ }))
    .first()
    .waitFor();
  // After a rotation the shell still has its former shape for a moment.
  await page.waitForFunction(() => (document.querySelector("[data-phone-navigation]") !== null) === innerWidth < 480);
  return (await page.locator(DRAWER).isVisible()) || (await opener.count()) > 0;
}

/** Opens the whole navigation if it is not open and resolves once it stands still. */
export async function openNavigation(page) {
  if (await hasDrawer(page)) {
    const drawer = page.locator(DRAWER);
    if (!(await drawer.isVisible())) await page.getByRole("button", { name: /^Open navigation/ }).click();
    await drawer.waitFor();
  } else {
    const expand = page.getByRole("button", { name: "Expand navigation" });
    if (await expand.isVisible()) await expand.click();
    await page.getByRole("button", { name: "Collapse navigation" }).waitFor();
  }
  await page.waitForFunction(() => !document.getAnimations().some((run) => run instanceof CSSTransition));
}

/** Closes it again: the drawer altogether, the column to its rail. */
export async function closeNavigation(page) {
  if (await hasDrawer(page)) {
    const drawer = page.locator(DRAWER);
    if (await drawer.isVisible()) await drawer.getByRole("button", { name: "Close", exact: true }).click();
    await drawer.waitFor({ state: "hidden" });
  } else {
    const collapse = page.getByRole("button", { name: "Collapse navigation" });
    if (await collapse.isVisible()) await collapse.click();
    await page.getByRole("button", { name: "Expand navigation" }).waitFor();
  }
}

/** Presses one of the top bar's actions by its name; on a phone the bar keeps them under "More workspace actions". */
export async function pressHeaderAction(page, name) {
  if (await hasDrawer(page)) {
    await page.getByRole("button", { name: "More workspace actions" }).click();
    await page
      .getByRole("region", { name: "More workspace actions" })
      .getByRole("button", { name, exact: true })
      .click();
  } else await page.getByRole("button", { name, exact: true }).click();
}

export const openTerminal = (page) => pressHeaderAction(page, "Open a terminal");
