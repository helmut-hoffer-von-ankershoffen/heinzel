import { act, render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { pairDevice } from "@/api/device";
import { NotPairedNotice } from "./NotPairedNotice";

const answer = (response: Response) => (() => Promise.resolve(response)) as unknown as typeof fetch;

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
  await act(() => pairDevice(answer(new Response("", { status: 500 }))));
  expect(screen.getByRole("status")).toHaveTextContent("This page isn't paired, so it is signed out after an hour.");
});
