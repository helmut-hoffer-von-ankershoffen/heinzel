// The small open model in Settings (ADR 0235): one press downloads it, a phone's connection is asked about first, and
// every end of a download is said plainly.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import type { SchemaLocalModelNow, SchemaOnThisMac } from "@/api/client";
import { Providers, queryClient } from "@/app/providers";
import { expectAccessible, mockApi } from "@/test/render";
import { leftOf, OnThisMac, sizeOf } from "./OnThisMac";

const model = (more: Partial<SchemaLocalModelNow> = {}): SchemaLocalModelNow => ({
  title: "Small open model",
  model: "Larch 2B",
  good_for: "Headings and sorting short notes.",
  licence: "Apache-2.0",
  page: "https://models.fixture.net/larch",
  size: 2_147_000_000,
  stage: "absent",
  got: 0,
  seconds_left: null,
  problem: "",
  metered: false,
  at_once: 4,
  letters: 12_000,
  ...more,
});
const now = (open: SchemaLocalModelNow | null, more: Partial<SchemaOnThisMac> = {}): SchemaOnThisMac => ({
  on: true,
  ready: false,
  says: "The small open model isn't downloaded yet, so simple rules make headings and topics.",
  apple: {
    title: "Apple's model",
    ready: false,
    says: "Apple Intelligence is switched off: turn it on in System Settings.",
    model: "",
  },
  open,
  ...more,
});

function show(first: SchemaOnThisMac, answers: Record<string, unknown> = {}) {
  sessionStorage.setItem("hz.token", "test-token");
  const { calls } = mockApi({ "/api/ai/on-this-mac": () => first, ...answers });
  const shown = render(
    <Providers client={queryClient()}>
      <OnThisMac on />
    </Providers>,
  );
  const sent = (path: string) => calls.filter((call) => call.url.includes(path));
  return { sent, ...shown };
}

it("shows what one press brings, and downloads only then", async () => {
  const { sent, container } = show(now(model()), {
    "/api/ai/fetch-model": () => now(model({ stage: "fetching", got: 310_000_000, seconds_left: 130 })),
  });
  const card = await screen.findByRole("region", { name: "Small open model" });
  expect(card).toHaveTextContent("Larch 2B · 2.1 GB · Apache-2.0");
  expect(screen.getByText(/turn it on in System Settings/)).toBeInTheDocument();
  await expectAccessible(container);
  expect(sent("fetch-model")).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Download" }));
  expect(await screen.findByText("310 MB of 2.1 GB, about 2 minutes left")).toBeInTheDocument();
  expect(screen.getByRole("progressbar", { name: "Download of the small open model" })).toBeInTheDocument();
  expect(sent("fetch-model")[0]?.url).toContain("metered=false");
});

it("asks first on a phone's connection", async () => {
  const { sent } = show(now(model({ metered: true })), {
    "/api/ai/fetch-model": () => now(model({ stage: "fetching" })),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Download" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Downloading 2.1 GB may cost you.");
  expect(sent("fetch-model")).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Download anyway" }));
  expect(sent("fetch-model")[0]?.url).toContain("metered=true");
});

it("says that a download was damaged and offers to try again", async () => {
  const problem = "What arrived is damaged, so it was thrown away.";
  const { sent } = show(now(model({ stage: "failed", problem })), {
    "/api/ai/fetch-model": () => now(model({ stage: "fetching" })),
  });
  expect(await screen.findByRole("alert")).toHaveTextContent(problem);
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(sent("fetch-model")).toHaveLength(1);
});

it("gives the space back after a second press", async () => {
  const { sent } = show(now(model({ stage: "ready", got: 2_147_000_000 }), { ready: true }), {
    "/api/ai/remove-model": () => now(model()),
  });
  await userEvent.click(await screen.findByRole("button", { name: "Remove" }));
  expect(screen.getByRole("alert")).toHaveTextContent("get 2.1 GB back");
  expect(sent("remove-model")).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Remove" }));
  expect(await screen.findByRole("button", { name: "Download" })).toBeInTheDocument();
});

it.each([
  [true, "It is on this Mac and starts when it is needed."],
  [false, "It is on this Mac, switched off."],
])("says whether the model that is here is switched on: %s", async (on, says) => {
  show(now(model({ stage: "ready" }), { on, ready: on }));
  expect(await screen.findByText(says)).toBeInTheDocument();
});

it("offers nothing where the model can't run, and shows no card without a plugin", async () => {
  const problem = "The small open model needs a Mac with an Apple chip.";
  const { unmount } = show(now(model({ stage: "unfit", problem })));
  expect(await screen.findByText(problem)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
  unmount();
  show(now(null));
  expect(await screen.findByText(/simple rules make headings/)).toBeInTheDocument();
  expect(screen.queryByRole("region")).not.toBeInTheDocument();
});

it("says sizes and times as a person would", () => {
  expect([sizeOf(310_400_000), sizeOf(2_147_023_008)]).toEqual(["310 MB", "2.1 GB"]);
  expect([leftOf(20), leftOf(70), leftOf(600)]).toEqual([
    "less than a minute left",
    "about a minute left",
    "about 10 minutes left",
  ]);
});
