import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Swatches } from "@/heinzel/NewHeinzelDraft";
import { shell } from "@/test/fixtures";
import { expectAccessible, mockApi } from "@/test/render";
import { renderAt } from "@/test/renderApp";

type Section = ReturnType<typeof within>;
/** The draft on the page of the Heinzels. */
const draft = async () => within(await screen.findByRole("form", { name: "Your new Heinzel" }));
const swatch = (section: Section, group: string, colour: string) =>
  within(section.getByRole("radiogroup", { name: group })).getByRole("radio", { name: colour });

const first = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV";
const second = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAW";
const look = { age: "grown", build: "regular", beard: null, hat: null, shirt: null, accessories: ["scarf"] };
const snapshot = (id: string, name: string) => ({
  session_id: id,
  heinzel_id: id,
  name,
  appearance: look,
  profile_revision: 1,
});
const sessions = [
  { session_id: first, name: "Alpha", state: "proposed" },
  { session_id: second, name: "Beta", state: "proposed" },
];
const checkInSchedule = {
  summary: "Five-minute check-in",
  cron: "*/5 * * * *",
  timezone: "UTC",
  status: "proposed",
  contract_version: 1,
  revision: 1,
  preview_hash: "a".repeat(64),
};

describe("the draft of a new Heinzel", () => {
  it("creates nothing until the styled draft is saved, then lands in its chat for the schedule", async () => {
    let stored = {
      ...snapshot(first, "New Heinzel"),
      messages: [],
      schedule: null as null | typeof checkInSchedule | (typeof checkInSchedule & { status: "active"; revision: 2 }),
    };
    const review = {
      id: "0123456789abcdef",
      personal_session_id: first,
      title: "Check-in approval",
      messages: [],
      actions: [
        {
          id: "schedule-action",
          tool: "heinzel_schedule_control",
          module: "heinzel",
          operation: "schedule-control",
          command: "hz heinzel schedule-control",
          arguments: {
            session_id: first,
            request_id: "approval-request",
            expected_revision: 1,
            action: "activate",
            expected_contract_version: 1,
            expected_preview_hash: checkInSchedule.preview_hash,
          },
          status: "pending",
        },
      ],
      costs: { spent_usd: 0, session_max_usd: 2, message_max_usd: 0.2 },
    };
    const created: Record<string, unknown>[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions: [] },
      "/api/heinzel/new-chat": async (request: Request) => {
        const body = await request.json();
        created.push(body);
        stored = { ...stored, name: body.name, appearance: body.appearance };
        return stored;
      },
      "/api/heinzel/session": () => stored,
      "/api/heinzel/profile": async (request: Request) => {
        const body = await request.json();
        stored = { ...stored, name: body.name, appearance: body.appearance, profile_revision: 2 };
        return stored;
      },
      "/api/heinzel/propose-check-in": () => {
        stored = { ...stored, schedule: checkInSchedule };
        return stored;
      },
      "/api/system/runner/chat/propose-schedule-control": review,
      "/api/system/runner/chat/confirm": () => {
        stored = { ...stored, schedule: { ...checkInSchedule, status: "active", revision: 2 } };
        return {
          ...review,
          actions: [{ ...review.actions[0], status: "done", result: "schedule active" }],
        };
      },
    });
    renderAt("/heinzel?create=1");
    const section = await draft();
    // The draft is local: it has a preview and no name yet, and nothing was sent.
    const save = await section.findByRole("button", { name: "Save and chat" });
    expect(save).toBeDisabled();
    fireEvent.change(section.getByLabelText("Name"), { target: { value: "Moss" } });
    fireEvent.click(swatch(section, "Hat colour", "Teal"));
    expect(section.getByRole("img", { name: /Appearance preview/ }).querySelector('[fill="#1F9488"]')).not.toBeNull();
    expect(created).toHaveLength(0);
    fireEvent.click(save);
    await waitFor(() => expect(created).toHaveLength(1));
    expect(created[0]).toMatchObject({
      request_id: expect.any(String),
      name: "Moss",
      appearance: { age: "grown", build: "regular", hat: "teal" },
    });
    expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).toBeNull();
    const chat = within(await screen.findByRole("complementary", { name: "Chat" }));
    expect(await chat.findByRole("heading", { name: "Moss" })).toBeInTheDocument();
    fireEvent.click(chat.getByRole("button", { name: /^More: / }));
    fireEvent.click(await chat.findByRole("button", { name: "Five-minute check-in" }));
    fireEvent.click(await chat.findByRole("button", { name: "Propose check-in schedule" }));
    fireEvent.click(await chat.findByRole("button", { name: "Review activation in chat" }));
    fireEvent.click(await chat.findByRole("button", { name: "Do it" }));
    expect(await chat.findByText("active")).toBeInTheDocument();
  });

  it("keeps the creation request and its exact name and look when a response is lost", async () => {
    const attempts: unknown[] = [];
    mockApi({
      ...shell,
      "/api/heinzel/sessions": { sessions },
      "/api/heinzel/new-chat": async (request: Request) => {
        const body = await request.json();
        attempts.push(body);
        return attempts.length === 1 ? { status: 503, body: { detail: "unknown" } } : snapshot(first, body.name);
      },
      "/api/heinzel/session": snapshot(first, "Fern"),
    });
    const mounted = renderAt("/heinzel?create=1");
    let section = await draft();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Fern" } });
    fireEvent.click(section.getByLabelText("Umbrella"));
    fireEvent.click(section.getByRole("button", { name: "Save and chat" }));
    await section.findByRole("button", { name: "Retry creation" });
    expect(section.getByRole("alert")).toHaveTextContent(/Could not confirm creation/);
    expect(section.getByLabelText("Name")).toBeDisabled();
    mounted.unmount();
    // A reload brings the unconfirmed draft back by itself, so the retry is the same request.
    renderAt("/heinzel");
    section = await draft();
    fireEvent.click(await section.findByRole("button", { name: "Retry creation" }));
    await waitFor(() => expect(attempts).toHaveLength(2));
    expect(attempts[1]).toEqual(attempts[0]);
    expect(attempts[0]).toMatchObject({ name: "Fern", appearance: { accessories: ["umbrella"] } });
    await waitFor(() => expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).toBeNull());
  });

  it("discards a draft without creating anything", async () => {
    const { calls } = mockApi({ ...shell, "/api/heinzel/sessions": { sessions } });
    const { container } = renderAt("/heinzel?create=1");
    const section = await draft();
    fireEvent.change(await section.findByLabelText("Name"), { target: { value: "Passing thought" } });
    await waitFor(() => expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).not.toBeNull());
    await expectAccessible(container);
    fireEvent.click(section.getByRole("button", { name: "Discard draft" }));
    expect(await screen.findByRole("button", { name: "New Heinzel" })).toBeEnabled();
    expect(screen.queryByRole("form", { name: "Your new Heinzel" })).not.toBeInTheDocument();
    expect(sessionStorage.getItem("hz.personal-heinzel.new-draft")).toBeNull();
    expect(calls.some((call) => new URL(call.url).pathname.endsWith("/heinzel/new-chat"))).toBe(false);
  });
});

/** A colour choice the test owns, as the draft holds one. */
function Picker() {
  const [value, setValue] = useState<"teal" | "blue" | null>("teal");
  return (
    <Swatches label="Hat colour" palette={{ teal: "#0f766e", blue: "#1d4ed8" }} value={value} onChange={setValue} />
  );
}

describe("colour swatches", () => {
  it("are one radio group: one tab stop, arrow keys, Home and End choose and move the focus", () => {
    render(<Picker />);
    const group = screen.getByRole("radiogroup", { name: "Hat colour" });
    const [theme, teal, blue] = within(group).getAllByRole("radio");
    expect([theme, teal, blue].map((radio) => radio?.getAttribute("tabindex"))).toEqual(["-1", "0", "-1"]);
    teal?.focus();
    fireEvent.keyDown(teal as HTMLElement, { key: "ArrowRight" });
    expect(blue).toHaveAttribute("aria-checked", "true");
    expect(blue).toHaveFocus();
    expect(blue).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(blue as HTMLElement, { key: "ArrowDown" });
    expect(theme).toHaveAttribute("aria-checked", "true");
    expect(theme).toHaveFocus();
    fireEvent.keyDown(theme as HTMLElement, { key: "End" });
    expect(blue).toHaveFocus();
    fireEvent.keyDown(blue as HTMLElement, { key: "Home" });
    expect(theme).toHaveAttribute("aria-checked", "true");
    fireEvent.keyDown(theme as HTMLElement, { key: "ArrowLeft" });
    expect(blue).toHaveAttribute("aria-checked", "true");
  });
});
