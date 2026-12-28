// The places whose tools a Heinzel uses, as a person sees them: one entry each, looking first, changes only on a card.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { posted, renderPage } from "@/test/heinzelPage";
import { ask, heinzelJobs, library, pip, reads } from "@/test/jobs";
import { expectAccessible, mockApi } from "@/test/render";
import { AccessAsk } from "./AccessAsk";
import { AccessSection } from "./AccessSection";
import { changeOf, onlyReads } from "./access";
import { placeWords } from "./places";
import type { Access } from "./types";

const slack = library({ place: "plugin:slack", name: "Slack", looks: ["find message"], stamp: "" });

function card(access: Access, has: Access = reads()) {
  mockApi({});
  const question = ask({ access, has });
  return renderPage(<AccessAsk ask={question} access={access} name="Pip" look={{}} busy={false} onAnswer={vi.fn()} />);
}

it("says in one sentence what it does there and names every tool on a press", async () => {
  const { container } = card({ may: [library({ changes: true })] });
  const line = screen.getByText(/^Looks things up in Town library and prepares changes there\. Each change waits/);
  expect(screen.getByText("Looks up: opening hours, find book")).not.toBeVisible();
  expect(screen.getByText("Prepares: reserve book")).not.toBeVisible();
  await userEvent.click(within(line).getByText("What exactly"));
  expect(screen.getByText("Looks up: opening hours, find book")).toBeVisible();
  expect(screen.getByText("Prepares: reserve book")).toBeVisible();
  expect(screen.getByText("Set up in Claude as “library”, and what answers is library-mcp")).toBeVisible();
  await expectAccessible(container);
});

it("hides what may be a key, and shows it when the person presses", async () => {
  const written = "words-server --api-key made-up-4711";
  const hidden = library({ behind: "words-server --api-key ••••" });
  const { calls } = mockApi({ "/api/system/claude/program": written });
  const question = ask({ access: { may: [hidden] }, has: reads() });
  const { container } = renderPage(
    <AccessAsk ask={question} access={{ may: [hidden] }} name="Pip" look={{}} busy={false} onAnswer={vi.fn()} />,
  );
  await userEvent.click(screen.getByText("What exactly"));
  expect(screen.getByText(/what answers is words-server --api-key ••••$/)).toBeVisible();
  const asked = () => calls.filter(({ url }) => new URL(url).pathname === "/api/system/claude/program");
  expect(asked()).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Show everything hidden in how library is started" }));
  expect(await screen.findByText(written)).toBeVisible();
  expect(new URL(asked()[0]?.url ?? "").searchParams.get("name")).toBe("library");
  await expectAccessible(container);
});

it("offers nothing to show where nothing is hidden", () => {
  card({ may: [library()] });
  expect(screen.queryByRole("button", { name: /^Show everything/ })).toBeNull();
});

it("says that words may travel only where there are two places", () => {
  card({ may: [...reads("calendar").may, library()] }).unmount();
  const travels = "What it finds at one of these places it may use at another";
  expect(screen.queryByText(travels)).toBeNull();
  card({ may: [library(), slack] });
  expect(screen.getByText(travels)).toBeVisible();
});

it("writes out what nobody would see in a place's own words", () => {
  render(<p>{placeWords(library({ name: "Town\u202e library" }))}</p>);
  expect(screen.getByText(/Town\\u\{202e\} library/)).toBeVisible();
});

it("counts changes, and another program behind the same name, as something new", () => {
  const [looks, changes, other] = [library(), library({ changes: true }), library({ stamp: "cd34" })];
  expect(changeOf({ may: [changes] }, { may: [looks] })).toEqual({ added: [changes], kept: [], lost: [] });
  expect(changeOf({ may: [looks] }, { may: [changes] })).toEqual({ added: [], kept: [looks], lost: [changes] });
  expect(changeOf({ may: [other] }, { may: [looks] })).toEqual({ added: [other], kept: [], lost: [] });
  const [more, less] = [library({ known: ["a1", "b2", "c3"] }), library({ known: ["a1"] })];
  expect(changeOf({ may: [more] }, { may: [looks] })).toEqual({ added: [more], kept: [], lost: [] });
  expect(changeOf({ may: [less] }, { may: [looks] })).toEqual({ added: [], kept: [less], lost: [] });
  expect(onlyReads({ may: [looks] })).toBe(false);
});

it("says whose word it is that a tool only looks, and names the tools at once", () => {
  card({ may: [library()] });
  expect(
    screen.getByText("Town library says these only read: opening hours, find book. hz can’t check that."),
  ).toBeVisible();
  expect(screen.queryByText(/changes nothing/)).toBeNull();
});

it("names the first tools of many, and all of them on a press", async () => {
  const looks = Array.from({ length: 11 }, (_, index) => `find ${index}`);
  card({ may: [library({ looks })] });
  expect(screen.getByText(/find 6, find 7 and 3 more\. hz can’t check that\.$/)).toBeVisible();
  await userEvent.click(screen.getByText("What exactly"));
  expect(screen.getByText(/^Looks up: .*find 10$/)).toBeVisible();
});

it("promises for hz and its plugins, whose marks are its own", () => {
  card({ may: [{ ...slack, place: "hz", name: "Heinzelmännchen" }, slack] });
  expect(screen.getByText(/^Looks things up in Heinzelmännchen and changes nothing there/)).toBeVisible();
  expect(screen.getByText(/^Looks things up in Slack and changes nothing there/)).toBeVisible();
  expect(screen.queryByText(/hz can’t check that/)).toBeNull();
});

it.each([
  [library({ stamp: "cd34" }), "Another program or address stands behind this name than the one you said yes to."],
  [library({ known: ["a1", "b2", "c3"] }), "Some of what it can do there changed since you said yes."],
])("says why a place needs another yes", (next, why) => {
  card({ may: [next] }, { may: [library()] });
  expect(screen.getByText(why)).toBeVisible();
  expect(screen.queryByText("No longer")).toBeNull();
});

it("offers the other places behind one press, first to look, then to prepare changes", async () => {
  const names = [slack, library()].map(({ place, name }) => ({ place, name }));
  const { calls } = mockApi({
    "/api/heinzel/jobs": () => heinzelJobs({ access: { may: [library()] } }),
    "/api/heinzel/job-places": () => names,
    "/api/heinzel/ask-access": () => ask({ by: "person", why: "", access: { may: [library(), slack] } }),
  });
  renderPage(<AccessSection sessionId={pip} name="Pip" retired={false} />);
  const more = await screen.findByRole("button", { name: "Let it use something else" });
  expect(calls.some(({ url }) => url.includes("job-places"))).toBe(false);
  await userEvent.click(more);
  expect(await screen.findByRole("button", { name: "Let it prepare changes in Town library" })).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Let it look things up in Slack" }));
  const wanted = { ...slack, name: "", looks: [], prepares: [], behind: "", known: [] };
  expect(await posted(calls, "/heinzel/ask-access")[0]?.json()).toEqual({
    session_id: pip,
    access: { may: [library(), wanted] },
  });
});

it("says why what the Claude app is connected to is missing, and where hz's own connections are", async () => {
  mockApi({
    "/api/heinzel/jobs": () => heinzelJobs({ access: { may: [] } }),
    "/api/heinzel/job-places": () => [],
  });
  const page = <AccessSection sessionId={pip} name="Pip" retired={false} />;
  const { container, router } = renderPage(page, `/heinzel/${pip}`);
  const line = /^Gmail, Slack and what else you connected in the Claude app are not listed: only Claude itself can/;
  await userEvent.click(await screen.findByRole("button", { name: "Let it use something else" }));
  expect(await screen.findByText(line)).toBeVisible();
  await expectAccessible(container);
  await userEvent.click(screen.getByRole("button", { name: "Open Connectors" }));
  expect(router.state.location).toMatchObject({ pathname: `/heinzel/${pip}`, search: "?settings=connectors" });
});

it("offers no place beside a folder", async () => {
  const folder: Access = { may: [{ kind: "folder", folder: "/home/ada/blog", rehearsal: false }] };
  mockApi({ "/api/heinzel/jobs": () => heinzelJobs({ access: folder }) });
  renderPage(<AccessSection sessionId={pip} name="Pip" retired={false} />);
  expect(await screen.findByText("A Heinzel that works in a folder reads none of your data.")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Let it use something else" })).toBeNull();
});
