import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { base } from "@/test/chat";
import { mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

it("finds the Doctor and Today screens by name and opens them", async () => {
  mockApi(base);
  const user = userEvent.setup();
  const { router } = renderAt("/profile");
  await user.keyboard("{Meta>}k{/Meta}");
  const palette = await screen.findByRole("dialog", { name: /Search/, hidden: true });
  const input = within(palette).getByRole("combobox", { hidden: true });
  await user.type(input, "doctor");
  const options = within(palette).getAllByRole("option", { hidden: true });
  expect(options[0]).toHaveTextContent(/^Doctor$/);
  // A setting is found by its name in the files too, but people read its title.
  await user.clear(input);
  await user.type(input, "log_level");
  expect(within(palette).getAllByRole("option", { hidden: true })[0]).toHaveTextContent(/^Log level/);
  await user.clear(input);
  await user.type(input, "calendar");
  expect(within(palette).getAllByRole("option", { hidden: true })[0]).toHaveTextContent(/^Open calendar$/);
  await user.clear(input);
  await user.type(input, "today{Enter}");
  expect(router.state.location.pathname).toBe("/");
});

it("stays open when the browser reports only now that it was closed before", async () => {
  mockApi(base);
  const user = userEvent.setup();
  renderAt("/profile");
  await user.keyboard("{Meta>}k{/Meta}");
  const palette = await screen.findByRole<HTMLDialogElement>("dialog", { name: /Search/, hidden: true });
  palette.open = true; // jsdom has no showModal
  fireEvent(palette, new Event("close"));
  expect(within(palette).getByRole("combobox")).toBeVisible();
  palette.open = false;
  fireEvent(palette, new Event("close"));
  expect(within(palette).queryByRole("combobox", { hidden: true })).toBeNull();
});
