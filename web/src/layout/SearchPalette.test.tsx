import { screen, within } from "@testing-library/react";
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
  await user.clear(input);
  await user.type(input, "today{Enter}");
  expect(router.state.location.pathname).toBe("/");
});
