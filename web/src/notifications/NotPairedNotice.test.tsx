import { act, render, screen } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";
import { pairDevice } from "@/api/device";
import { NotPairedNotice } from "./NotPairedNotice";

const answer = (response: Response) => (() => Promise.resolve(response)) as unknown as typeof fetch;

// What an earlier test left said is cleared by a page that pairs.
beforeEach(async () => {
  sessionStorage.setItem("hz.token", "session");
  await pairDevice(answer(Response.json({ token: "hzd_device" })));
  localStorage.clear();
  sessionStorage.clear();
});

it("says that a page the host would not pair is signed out after an hour, with the host's reason", async () => {
  sessionStorage.setItem("hz.token", "session");
  render(<NotPairedNotice />);
  expect(screen.queryByRole("status")).toBeNull();
  const full = "100 devices are paired already; remove one with `hz ui serve --revoke ID`";
  await act(() => pairDevice(answer(Response.json({ error: full }, { status: 409 }))));
  expect(screen.getByRole("status")).toHaveTextContent(
    `This page isn't paired, so it is signed out after an hour: ${full}`,
  );
  await act(() => pairDevice(answer(Response.json({ token: "hzd_device" }))));
  expect(screen.queryByRole("status")).toBeNull(); // paired after all
});

it("still says it when the host gave no reason", async () => {
  sessionStorage.setItem("hz.token", "session");
  render(<NotPairedNotice />);
  await act(() => pairDevice(answer(new Response("", { status: 409 }))));
  expect(screen.getByRole("status")).toHaveTextContent("This page isn't paired, so it is signed out after an hour.");
});

it("says nothing when the page signed in with a device's own key, as the phone app does", async () => {
  sessionStorage.setItem("hz.token", `hzd_${"a".repeat(40)}`);
  render(<NotPairedNotice />);
  const refused = "Refused: pair with the link `hz ui serve` opened, not with a device token.";
  await act(() => pairDevice(answer(Response.json({ error: refused }, { status: 403 }))));
  expect(screen.queryByRole("status")).toBeNull();
});
