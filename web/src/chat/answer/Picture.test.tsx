import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, it, vi } from "vitest";
import { api } from "@/api/client";
import { expectAccessible } from "@/test/render";
import { Answer } from "./Answer";
import { plainText } from "./plainText";
import { referenceOf } from "./reference";

const SOURCE = "https://commons.wikimedia.org/wiki/File:Robin.jpg";
const ROBIN = `![Robin](picture:f-abcdef/1280x640 "${SOURCE}")`;
const KEPT = {
  file: "f-abcdef",
  width: 1280,
  height: 640,
  source: SOURCE,
  words: "A robin in Porto",
  by: "Ada",
  licence: "CC BY 4.0",
  picture: "AAAA",
  bytes: 3,
};

const show = (text: string, state: "whole" | "writing" = "whole") =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retryDelay: 0 } } })}>
      <MemoryRouter>
        <Answer sessionId="s1" messageId="m1" text={text} state={state} />
      </MemoryRouter>
    </QueryClientProvider>,
  );

const get = vi.spyOn(api, "GET");
const answers = (data: unknown, status = 200) =>
  get.mockResolvedValue({
    data: status === 200 ? data : undefined,
    error: status === 200 ? undefined : { detail: "gone" },
    response: new Response(null, { status }),
  } as never);

beforeEach(() => {
  get.mockReset(); // in braces: what a hook gives back is run after the test
});

it("draws a picture hz keeps, with where it is from, and opens it large", async () => {
  answers(KEPT);
  const { container } = show(`- The robin\n  ${ROBIN}\n- The wren`);
  const picture = await screen.findByRole("img", { name: "Robin" });
  expect(picture).toHaveAttribute("src", "data:image/jpeg;base64,AAAA");
  expect(screen.getByRole("link", { name: "Where the picture is from: Wikimedia" })).toHaveAttribute("href", SOURCE);
  expect(screen.getByText(/Ada, CC BY 4.0/)).toBeVisible();
  await expectAccessible(container);
  fireEvent.click(screen.getByRole("button", { name: "Look at the picture “Robin” large" }));
  const large = await screen.findByRole("dialog", { name: "Robin" });
  expect(within(large).getByText("A robin in Porto")).toBeVisible();
});

it("keeps its place before it is there, and while the answer is written nothing in it can be pressed", async () => {
  get.mockReturnValue(new Promise(() => {}) as never);
  const { container, unmount } = show(ROBIN);
  const place = container.querySelector<HTMLElement>("[data-picture]");
  expect(place?.style.getPropertyValue("--wide")).toContain("2.0000");
  expect(screen.queryByRole("img")).toBeNull();
  unmount();
  answers(KEPT);
  show("Here: ![Robin](picture:f-abcdef/1280x640) and ![Wren](pict", "writing");
  expect(await screen.findByRole("img", { name: "Robin" })).toBeVisible();
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByRole("button")).toBeDisabled();
});

it("says in one line that a picture is gone, and keeps the link", async () => {
  answers(null, 404);
  const { container } = show(ROBIN);
  await waitFor(() => expect(container).toHaveTextContent("The picture “Robin” can't be shown."));
  expect(screen.getByRole("link")).toHaveAttribute("href", SOURCE);
  expect(screen.queryByRole("img")).toBeNull();
});

it("asks again by itself when hz gave no answer, and says so until the picture is there", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    get.mockRejectedValue(new TypeError("Failed to fetch"));
    const { container } = show(ROBIN);
    await waitFor(() => expect(container).toHaveTextContent("can't be shown"));
    answers(KEPT);
    await vi.advanceTimersByTimeAsync(11_000);
    expect(await screen.findByRole("img", { name: "Robin" })).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

it("does not ask again for a picture hz does not have", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    answers(null, 404);
    const { container } = show(ROBIN);
    await waitFor(() => expect(container).toHaveTextContent("can't be shown"));
    const asked = get.mock.calls.length;
    await vi.advanceTimersByTimeAsync(31_000);
    expect(get).toHaveBeenCalledTimes(asked);
  } finally {
    vi.useRealTimers();
  }
});

it("loads no picture from any other address", () => {
  const { container } = show(
    "![Spy](https://example.com/spy.png) ![x](picture:../../etc/1x1) ![y](data:image/png;base64,AA)",
  );
  expect(container.querySelector("img")).toBeNull();
  expect(get).not.toHaveBeenCalled();
  expect(screen.getByRole("link")).toHaveAttribute("href", "https://example.com/spy.png");
  expect(referenceOf("picture:f-abcdef/0x10")).toBeNull();
});

it("is copied as its words and its link", () => {
  expect(plainText(`A bird:\n\n${ROBIN}`)).toBe(`A bird:\n\nRobin (${SOURCE})`);
  expect(plainText("![Robin](picture:f-abcdef/1280x640)")).toBe("Robin");
});
