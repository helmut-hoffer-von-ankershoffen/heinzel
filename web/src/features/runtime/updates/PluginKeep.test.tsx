import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { UpdatePlanDetails } from "@/features/runtime/updates/UpdatePlanDetails";
import { expectAccessible, mockApi } from "@/test/render";

const plan = (action: "unreadable" | "kept", remembered: boolean) => ({
  current: "0.1.0",
  latest: "0.2.0",
  core: "",
  desktop: false,
  desktop_running: false,
  daemon: false,
  token: "t",
  plugins: [
    {
      distribution: "heinzel-example",
      installed: "1.0.0",
      action,
      detail: "Can't read its repository: GitHub refused access.",
      remembered,
    },
  ],
});

it.each([
  ["unreadable", false, "Skip heinzel-example: keep installed version", "false"],
  ["kept", true, "Let heinzel-example update again", "true"],
] as const)("names the %s plugin and saves the choice", async (action, remembered, button, undo) => {
  const { calls } = mockApi({ "/api/system/keep": { kept: [], message: "Saved." } });
  const changed = vi.fn();
  const { container } = render(
    <Providers client={queryClient()}>
      <UpdatePlanDetails plan={plan(action, remembered)} desktop onDesktop={() => {}} onChoice={changed} />
    </Providers>,
  );
  expect(screen.getByText(/GitHub refused access/)).toBeInTheDocument();
  expect(calls).toHaveLength(0);
  await expectAccessible(container);
  await userEvent.setup().click(screen.getByRole("button", { name: button }));
  expect(await screen.findByText("Saved.")).toBeInTheDocument();
  const asked = new URL(calls[0]?.url ?? "");
  expect([asked.searchParams.get("plugin"), asked.searchParams.get("undo")]).toEqual(["heinzel-example", undo]);
  expect(changed).toHaveBeenCalled();
});

it("says why the server refused to let a plugin update again", async () => {
  const why = "heinzel-example stays as installed: its repository can't be read.";
  mockApi({ "/api/system/keep": () => new Response(JSON.stringify({ error: why }), { status: 400 }) });
  render(
    <Providers client={queryClient()}>
      <UpdatePlanDetails plan={plan("kept", true)} desktop onDesktop={() => {}} onChoice={() => {}} />
    </Providers>,
  );
  await userEvent.setup().click(screen.getByRole("button", { name: "Let heinzel-example update again" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(why);
});
