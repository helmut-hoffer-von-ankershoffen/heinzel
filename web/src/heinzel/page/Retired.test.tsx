import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { snapshot } from "@/test/heinzelPage";
import { mockApi } from "@/test/render";
import type { HeinzelMove } from "@/workspaces/moves";
import { Retired } from "./Retired";

const here: HeinzelMove = {
  ...{ way: "here", to: "", connection: "", can_stay: false, can_take_back: false, says: "" },
  ...{ homes: [], moved_in: null },
};

function show(move: HeinzelMove) {
  mockApi({ "/api/heinzel/heinzel-move": move, "/api/heinzel/neighbours": { heinzels: [] } });
  render(
    <Providers client={queryClient()}>
      <Retired snapshot={{ ...snapshot, state: "retired" }} />
    </Providers>,
  );
}

it("brings back one that is retired here", async () => {
  show(here);
  expect(await screen.findByRole("button", { name: "Bring Helmi back" })).toBeEnabled();
});

it("says where one lives that has moved, and offers no press that its new home alone can do", async () => {
  const says = "It lives on birch now";
  show({ ...here, way: "elsewhere", to: "birch", connection: `ws-${"1".repeat(32)}`, says });
  expect(await screen.findByText(says)).toBeVisible();
  expect(screen.queryByRole("button", { name: "Bring Helmi back" })).not.toBeInTheDocument();
});
