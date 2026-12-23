// Escape closes the restart question of the web server alone, and one layer only while the key is held.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { config, shell } from "@/test/fixtures";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

const ask = async () => {
  mockApi({
    ...shell,
    "/api/system/config/show": config,
    "/api/lifecycle": { instance: "a", version: "1.0.0", restartable: true },
  });
  renderAt("/?settings=web-server");
  const settings = within(await screen.findByRole("dialog", { name: "Settings" }));
  await userEvent.click(await settings.findByRole("button", { name: /Restart/ }));
  await settings.findByRole("alertdialog");
  return () => fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
};

it("closes the restart question of the web server alone", async () => {
  const pressEscape = await ask();
  pressEscape();
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(screen.getByRole("dialog", { name: "Settings" })).toBeInTheDocument();
});

it("closes one layer while the key is held", async () => {
  await ask();
  const target = document.activeElement ?? document.body;
  fireEvent.keyDown(target, { key: "Escape" });
  fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape", repeat: true });
  expect(screen.getByRole("dialog", { name: "Settings" })).toBeInTheDocument();
});
