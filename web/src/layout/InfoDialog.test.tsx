import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Providers, queryClient } from "@/app/providers";
import { ordinal } from "@/i18n";
import { expectAccessible, mockApi } from "@/test/render";
import { InfoDialog, testVersionLine } from "./InfoDialog";

afterEach(() => vi.unstubAllGlobals());

const NEWS = [
  { version: "0.9.99rc75", day: "2026-12-25", sentences: ["Cards can be grabbed.", "The clock is back."] },
  { version: "0.9.99rc74", day: "2026-12-25", sentences: ["Tell a Heinzel what to do, and when."] },
  { version: "0.9.98", day: null, sentences: [], changes: [] },
];
const NEWER = [{ version: "0.9.100.dev3", day: "2026-12-26", sentences: ["You can go on where you were."] }];
const newer = (request: Request) => new URL(request.url).searchParams.get("newer") === "true";

function open(answers: Record<string, unknown> = {}) {
  sessionStorage.setItem("hz.token", "test-token");
  const api = mockApi({
    "/api/system/changelog/news": (request: Request) => (newer(request) ? NEWER : NEWS),
    "/api/system/changelog": (request: Request) =>
      newer(request)
        ? [{ version: "0.9.100.dev3", date: "2026-12-26", published_at: null, notes: "- a commit ahead", url: null }]
        : "## [0.9.99rc75]\n\n- **ci:** a commit",
    ...answers,
  });
  const view = render(
    <Providers client={queryClient()}>
      <InfoDialog panel="changelog" onClose={() => undefined} />
    </Providers>,
  );
  const asked = () => api.calls.map((call) => new URL(call.url)).map((url) => `${url.pathname}${url.search}`);
  return { ...view, asked };
}

describe("What's new", () => {
  it("says in plain sentences what each version brings, and what a test version is", async () => {
    const { container, asked } = open();
    const dialog = screen.getByRole("dialog", { name: "What's new" });
    const own = (await within(dialog).findByRole("heading", { name: /0\.9\.99rc75/ })).closest("section");
    expect(own).toHaveTextContent("25 Dec 2026");
    expect(within(own as HTMLElement).getAllByRole("listitem")).toHaveLength(2);
    expect(dialog).toHaveTextContent("0.9.99rc75 is the 75th test version on the way to 0.9.99.");
    expect(within(dialog).getByText("Tell a Heinzel what to do, and when.")).toBeVisible();
    expect(within(dialog).getByText("Small repairs, nothing you need to know.")).toBeVisible();
    expect(asked()).toEqual(["/api/system/changelog/news?newer=false"]);
    await expectAccessible(container);
  });

  it("loads everything for programmers only when asked, and puts the reader at its start", async () => {
    const { asked } = open();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Everything, for programmers" }));
    expect(await screen.findByText("a commit")).toBeVisible();
    expect(asked().at(-1)).toBe("/api/system/changelog?newer=false");
    expect(screen.getByRole("heading", { name: "Everything, for programmers" })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Everything, for programmers" })).not.toBeInTheDocument();
    // The other tab starts with its own sentences again.
    await user.click(screen.getByRole("tab", { name: "Newer versions" }));
    expect(await screen.findByText("You can go on where you were.")).toBeVisible();
    expect(screen.getByRole("heading", { name: /^0\.9\.100-dev\.3/ })).toBeVisible();
    expect(screen.queryByText("a commit")).not.toBeInTheDocument();
    expect(asked()).toHaveLength(3);
    await user.click(screen.getByRole("button", { name: "Everything, for programmers" }));
    expect(await screen.findByText("a commit ahead")).toBeVisible();
  });

  it("shows a picture of an entry in the full list as a thumbnail", async () => {
    open({ "/api/system/changelog": "## [0.9.98]\n\n- New\n\n  ![The new pane](/changelog-media/0.9.98/pane.png)\n" });
    await userEvent.setup().click(await screen.findByRole("button", { name: "Everything, for programmers" }));
    const thumbnail = await screen.findByRole("button", { name: "Enlarge: The new pane" });
    expect(within(thumbnail).getByRole("img", { name: "The new pane" })).toHaveAttribute(
      "src",
      "/changelog-media/0.9.98/pane.png",
    );
  });

  it("says that nothing is newer", async () => {
    open({ "/api/system/changelog/news": (request: Request) => (newer(request) ? [] : NEWS) });
    await userEvent.setup().click(screen.getByRole("tab", { name: "Newer versions" }));
    await waitFor(() => expect(screen.getByText("You have the newest release.")).toBeVisible());
  });

  it("counts only test versions, as people count", () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 75, 102, 111].map(ordinal).join(" ")).toBe(
      "1st 2nd 3rd 4th 11th 12th 13th 21st 75th 102nd 111th",
    );
    expect(testVersionLine("0.9.99")).toBeNull();
    expect(testVersionLine("0.9.100.dev3")).toBeNull();
  });
});
