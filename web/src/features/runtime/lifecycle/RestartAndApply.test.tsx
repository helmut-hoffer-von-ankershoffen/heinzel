import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { LifecycleTransport } from "./controller";
import { RestartAndApply } from "./RestartAndApply";

const before = { instance: "old", version: "0.7.7", restartable: true };
const after = { ...before, instance: "new" };

function server() {
  return {
    read: vi.fn<LifecycleTransport["read"]>().mockResolvedValue(after).mockResolvedValueOnce(before),
    restart: vi.fn<LifecycleTransport["restart"]>().mockResolvedValue({ restarting: true, instance: before.instance }),
    verify: vi
      .fn<LifecycleTransport["verify"]>()
      .mockImplementation(async (expected) => ({ ...expected, matches: true, mismatched: [] })),
  };
}

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it("shows affected target and settings, and requires explicit confirmation without losing the open draft", async () => {
  const transport = server();
  const onApplied = vi.fn();
  render(
    <>
      <textarea aria-label="Chat draft" defaultValue="Keep my unsent draft" />
      <RestartAndApply changes={["Primary time zone"]} options={{ transport }} onApplied={onApplied} />
    </>,
  );
  const draft = screen.getByRole("textbox", { name: "Chat draft" });
  expect(transport.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  expect(screen.getByRole("alertdialog", { name: "Restart now" })).toBeVisible();
  expect(screen.getByText("Primary time zone")).toBeVisible();
  expect(transport.restart).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("alertdialog")).toBeNull();
  expect(transport.read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  expect(screen.getByRole("status")).toHaveTextContent("Applied");
  expect(onApplied).toHaveBeenCalledWith(after);
  expect(screen.getByRole("textbox", { name: "Chat draft" })).toBe(draft);
  expect(draft).toHaveValue("Keep my unsent draft");
  expect(transport.restart).toHaveBeenCalledOnce();
});

it("keeps failed verification actionable and Check again only observes the replacement", async () => {
  const transport = server();
  transport.read.mockResolvedValue(before);
  const onApplied = vi.fn();
  render(
    <RestartAndApply
      changes={["Primary time zone"]}
      options={{ transport, timeout: 50, interval: 10 }}
      onApplied={onApplied}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  expect(screen.getByRole("status")).toHaveTextContent("Restarting…");
  await act(async () => vi.advanceTimersByTimeAsync(50));
  expect(screen.getByRole("alert")).toHaveTextContent("has not come back yet");
  expect(screen.queryByText("Applied")).toBeNull();
  expect(screen.queryByRole("button", { name: "Restart now" })).toBeNull();
  expect(onApplied).not.toHaveBeenCalled();
  transport.read.mockResolvedValue(after);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Check again" })));
  expect(screen.getByRole("status")).toHaveTextContent("Applied");
  expect(transport.restart).toHaveBeenCalledOnce();
});

it("does not replay a restart when its acknowledgement is lost; Check again only observes", async () => {
  const transport = server();
  const order: string[] = [];
  transport.read.mockResolvedValue(before);
  transport.restart.mockImplementation(async () => {
    order.push("restart-post");
    throw new TypeError("connection dropped after the server accepted restart");
  });
  render(
    <RestartAndApply
      changes={["Primary time zone"]}
      options={{
        transport,
        timeout: 50,
        interval: 10,
        onObservation: () => order.push("observation-saved"),
      }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  await act(async () => vi.advanceTimersByTimeAsync(50));

  expect(screen.getByRole("alert")).toHaveTextContent("has not come back yet");
  expect(screen.getByRole("button", { name: "Check again" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Restart now" })).toBeNull();
  transport.read.mockResolvedValue(after);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Check again" })));

  expect(screen.getByRole("status")).toHaveTextContent("Applied");
  expect(transport.restart).toHaveBeenCalledOnce();
  expect(order).toEqual(["observation-saved", "restart-post"]);
});

it("cancels owned polling on unmount without claiming that the server mutation was cancelled", async () => {
  const transport = server();
  transport.read.mockResolvedValue(before);
  const onApplied = vi.fn();
  const view = render(
    <RestartAndApply changes={["Primary time zone"]} options={{ transport, interval: 10 }} onApplied={onApplied} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  view.unmount();
  await act(async () => vi.runAllTimersAsync());
  expect(transport.restart).toHaveBeenCalledOnce();
  expect(onApplied).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
});

it("offers Apply again, not a futile Check again, when the server never restarted", async () => {
  const transport = server();
  transport.read.mockResolvedValue(before);
  const onNotRestarted = vi.fn();
  render(
    <RestartAndApply
      changes={["Primary time zone"]}
      onNotRestarted={onNotRestarted}
      options={{ transport, interval: 100, staleAfter: 1_000 }}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  await act(async () => vi.advanceTimersByTimeAsync(1_100));
  expect(screen.getByRole("alert")).toHaveTextContent("No restart happened");
  expect(screen.queryByRole("button", { name: "Check again" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Stop checking" })).toBeNull();
  expect(onNotRestarted).toHaveBeenCalledOnce();
  transport.read.mockResolvedValueOnce(before).mockResolvedValue(after);
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  expect(screen.getByRole("status")).toHaveTextContent("Applied");
  expect(transport.restart).toHaveBeenCalledTimes(2);
});

it("stops checking at once and leaves no waiting status behind", async () => {
  const transport = server();
  transport.read.mockResolvedValueOnce(before).mockImplementation(() => new Promise(() => {}));
  render(<RestartAndApply changes={["Primary time zone"]} options={{ transport }} />);
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  expect(screen.getByRole("status")).toHaveTextContent("Restarting…");
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "Stop checking" })));
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByRole("alert")).toHaveTextContent("Stopped checking");
  expect(screen.getByRole("button", { name: "Check again" })).toBeVisible();
  await act(async () => vi.advanceTimersByTimeAsync(20)); // the question's focus goes back to its button after the click
  expect(vi.getTimerCount()).toBe(0);
});

it("offers the action again for a change staged after one this server saved for its next start", async () => {
  const transport = server();
  transport.read.mockReset().mockResolvedValue({ ...before, restartable: false });
  const onUnsupported = vi.fn();
  const props = {
    options: { transport },
    onUnsupported,
    deferredMessage: "Saved for the next start.",
  };
  const { rerender } = render(<RestartAndApply {...props} changes={["Mail"]} />);
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  expect(onUnsupported).toHaveBeenCalledOnce();
  expect(screen.getByRole("status")).toHaveTextContent("Saved for the next start.");
  expect(screen.queryByRole("button", { name: "Restart now" })).toBeNull();
  rerender(<RestartAndApply {...props} changes={["Mail", "Calendar"]} />);
  fireEvent.click(screen.getByRole("button", { name: "Restart now" }));
  await act(async () =>
    fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Restart now" })),
  );
  expect(onUnsupported).toHaveBeenCalledTimes(2);
  expect(transport.restart).not.toHaveBeenCalled();
});
