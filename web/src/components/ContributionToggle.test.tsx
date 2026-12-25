import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ScrollText } from "lucide-react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SchemaOperationCall } from "@/api/client";
import { expectAccessible } from "@/test/render";
import {
  type ApplySettings,
  ContributionToggle,
  type ContributionToggleControl,
  PENDING_LIMIT_MS,
} from "./ContributionToggle";
import { PaneAction } from "./PaneActions";

const ORIGIN = "https://workstation.tail-example.ts.net";

function call(operation: string): SchemaOperationCall {
  return {
    method: "POST",
    path: `/example/${operation}`,
    body: {},
    query: {},
    read_only: false,
    show_command: true,
    command: `hz example ${operation}`,
    summary: `${operation} this service`,
  };
}

function control(changes: Partial<ContributionToggleControl> = {}): ContributionToggleControl {
  return {
    label: "Share this service",
    checked: false,
    requested: false,
    enable: { call: call("enable") },
    disable: { call: call("disable") },
    apply_settings: {},
    ...changes,
  };
}

function sentRequest(index = 0): Request {
  const request = vi.mocked(fetch).mock.calls[index]?.[0];
  if (!(request instanceof Request)) throw new Error("Expected an owned API request");
  return request;
}

function show(value = control()) {
  const refresh = vi.fn(async () => value);
  const applySettings = vi.fn(async () => {});
  const props = { control: value, refresh, applySettings };
  return { ...render(<ContributionToggle {...props} />), ...props };
}

beforeEach(() => {
  sessionStorage.setItem("hz.token", "session-for-tests");
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => Response.json({})),
  );
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

// Provider wording and fields from heinzel-tailscale 0.9.10, Plugins aa6cd4b:
// _service.Sharing._state and __init__.sharing; host_test covers the guarded server mutation.
describe("Tailscale 0.9.10 projected adoption", () => {
  function route(requested: boolean, adoptable = true) {
    const summary = adoptable ? "Private route to this Heinzel found." : "Existing Tailscale route in use.";
    return control({
      label: "Share over Tailscale",
      requested,
      status: requested ? null : summary,
      problem: requested ? summary : null,
      explanation: adoptable
        ? `${requested ? "Try again" : "Turn sharing on"} to let Heinzel manage this route.`
        : "Open sharing in the Heinzel web app that this route points to.",
      enable: { call: { ...call("enable"), path: "/tailscale/enable" } },
      disable: { call: { ...call("disable"), path: "/tailscale/disable" } },
    });
  }

  it.each([false, true])("renders the existing adoption gesture (requested=%s)", async (requested) => {
    const user = userEvent.setup();
    const { refresh, applySettings } = show(route(requested));
    expect(screen.getByRole("status")).toHaveTextContent("Private route to this Heinzel found.");
    await user.click(screen.getByText("Details"));
    expect(
      screen.getByText(`${requested ? "Try again" : "Turn sharing on"} to let Heinzel manage this route.`),
    ).toBeVisible();
    expect(fetch).not.toHaveBeenCalled();
    await user.click(requested ? screen.getByRole("button", { name: "Try again" }) : screen.getByRole("switch"));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(fetch).toHaveBeenCalledOnce();
    expect(new URL(sentRequest().url).pathname).toBe("/api/tailscale/enable");
    expect(await sentRequest().json()).toEqual({});
    expect(applySettings).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });

  it("preserves foreign-route guidance without claiming readiness or granting access", async () => {
    const user = userEvent.setup();
    show(route(false, false));
    expect(screen.getByRole("status")).toHaveTextContent("Existing Tailscale route in use.");
    await user.click(screen.getByText("Details"));
    expect(screen.getByText("Open sharing in the Heinzel web app that this route points to.")).toBeVisible();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("deduplicates first and repeated failures while retaining distinct diagnostics", async () => {
    const user = userEvent.setup();
    const value = route(true, false);
    vi.mocked(fetch).mockImplementation(async () =>
      Response.json({ error: `${value.explanation?.toUpperCase()}\nHandler remains on port 443.` }, { status: 400 }),
    );
    const { refresh, applySettings } = show(value);
    await user.click(screen.getByText("Details"));
    for (let attempt = 1; attempt <= 2; attempt++) {
      await user.click(screen.getByRole("button", { name: "Try again" }));
      await waitFor(() => expect(refresh).toHaveBeenCalledTimes(attempt));
      expect(screen.getByRole("alert")).toHaveTextContent("Could not finish turning it on.");
      const text = screen.getByText(/Handler remains on port 443/).textContent ?? "";
      expect(text.match(/open sharing in the heinzel web app/gi)).toHaveLength(1);
      expect(text).toContain("Handler remains on port 443.");
      expect(new URL(sentRequest(attempt - 1).url).pathname).toBe("/api/tailscale/enable");
      expect(screen.queryByRole("link")).not.toBeInTheDocument();
    }
    expect(applySettings).not.toHaveBeenCalled();
  });

  it("names a command the explanation already gives only once, however the failure words it", async () => {
    const user = userEvent.setup();
    const value = control({
      label: "Share over Tailscale",
      requested: true,
      problem: "Last change did not finish. Check Tailscale Serve.",
      explanation:
        "To see what is left, run:\ntailscale serve status\nTo delete what is left of the mapping, run:\ntailscale serve --https=443 off",
      enable: { call: { ...call("enable"), path: "/tailscale/enable" } },
    });
    vi.mocked(fetch).mockImplementation(async () =>
      Response.json(
        {
          error:
            "Tailscale Serve changed while Heinzel was turning sharing on. To see the current state, run: tailscale serve status. Then try again.",
        },
        { status: 400 },
      ),
    );
    const { refresh } = show(value);
    await user.click(screen.getByText("Details"));
    for (let attempt = 1; attempt <= 2; attempt++) {
      await user.click(screen.getByRole("button", { name: "Try again" }));
      await waitFor(() => expect(refresh).toHaveBeenCalledTimes(attempt));
      const text = screen.getByText(/To delete what is left/).textContent ?? "";
      expect(text.match(/tailscale serve status/g)).toHaveLength(1);
      expect(text).toContain("tailscale serve --https=443 off");
      expect(text).toContain("Then try again.");
    }
  });
});

describe("generic provider toggle", () => {
  it.each([true, false])("shows the live switch state as visible text (%s)", (checked) => {
    show(control({ checked, requested: checked }));
    expect(screen.getByRole("switch", { name: "Share this service" })).toHaveAttribute("aria-checked", String(checked));
    expect(screen.getByText(checked ? "On" : "Off")).toBeVisible();
  });
  it("says nothing about readiness when the toggle is simply off", () => {
    show(control({ checked: false, requested: false }));
    expect(screen.getByText("Off")).toBeVisible();
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(screen.queryByText(/not verified/i)).not.toBeInTheDocument();
  });
  it("one gesture sends the host-built private JSON call without query or a second confirmation", async () => {
    const user = userEvent.setup();
    const value = control({
      enable: { call: { ...call("enable"), body: { count: 3 }, query: { ignored: "private" } } },
    });
    const { refresh, applySettings } = show(value);
    await user.click(screen.getByRole("switch", { name: "Share this service" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(fetch).toHaveBeenCalledOnce();
    const request = sentRequest();
    expect(new URL(request.url).pathname).toBe("/api/example/enable");
    expect(new URL(request.url).search).toBe("");
    expect(request.headers.get("Authorization")).toBe("Bearer session-for-tests");
    expect(request.headers.get("Content-Type")).toBe("application/json");
    expect(await request.json()).toEqual({ count: 3 });
    expect(applySettings).not.toHaveBeenCalled();
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
  });

  it("shows the person's choice: switched on but not live yet reads On and Turning on…", async () => {
    const user = userEvent.setup();
    const { refresh } = show(control({ requested: true }));
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("On")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent(/^Turning on…$/);
    expect(screen.queryByText(/requested|not ready|cancel/i)).not.toBeInTheDocument();
    await user.click(screen.getByRole("switch"));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(new URL(sentRequest().url).pathname).toBe("/api/example/disable");
  });

  it("rereads generic status metadata before applying through the injected lifecycle controller", async () => {
    const user = userEvent.setup();
    const steps: string[] = [];
    const expected = { "hz.ui_allowed_origins": [ORIGIN] };
    vi.mocked(fetch).mockImplementation(async () => {
      steps.push("post");
      return Response.json({ unrelated: true });
    });
    const refresh = vi.fn(async () => {
      steps.push("refresh");
      return control({ requested: true, apply_settings: expected });
    });
    const applySettings = vi.fn(async (_expected: ApplySettings, signal: AbortSignal) => {
      expect(signal.aborted).toBe(false);
      steps.push("apply");
    });
    render(<ContributionToggle control={control()} refresh={refresh} applySettings={applySettings} />);
    await user.click(screen.getByRole("switch"));
    await waitFor(() => expect(steps).toEqual(["post", "refresh", "apply", "refresh"]));
    expect(applySettings).toHaveBeenCalledWith(expected, expect.any(AbortSignal));
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
  });

  it("does not replay a refused mutation or start a restart after it", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValue(
      Response.json({ error: "A conflicting owner changed the mapping." }, { status: 400 }),
    );
    const { refresh, applySettings } = show();
    await user.click(screen.getByRole("switch"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Could not finish turning it on\. Try again\.$/);
    expect(screen.getByText("A conflicting owner changed the mapping.")).not.toBeVisible();
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(fetch).toHaveBeenCalledOnce();
    expect(applySettings).not.toHaveBeenCalled();
  });

  it("shows apply failure without claiming ON or retrying the mutation", async () => {
    const user = userEvent.setup();
    const refresh = vi.fn(async () => control({ requested: true, apply_settings: { "clock.zone": "Europe/Berlin" } }));
    const applySettings = vi.fn(async () => {
      throw new Error("The replacement loaded a different configuration.");
    });
    render(<ContributionToggle control={control()} refresh={refresh} applySettings={applySettings} />);
    await user.click(screen.getByRole("switch"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Could not finish turning it on\. Try again\.$/);
    expect(screen.getByText(/different configuration/)).not.toBeVisible();
    expect(fetch).toHaveBeenCalledOnce();
    expect(applySettings).toHaveBeenCalledOnce();
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.queryByText("On")).not.toBeInTheDocument();
  });

  it("suppresses repeated gestures while the first request is unresolved", async () => {
    let complete: ((response: Response) => void) | undefined;
    vi.mocked(fetch).mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    show();
    fireEvent.click(screen.getByRole("switch"));
    fireEvent.click(screen.getByRole("switch"));
    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    expect(screen.getByRole("switch")).toBeDisabled();
    await act(async () => complete?.(Response.json({})));
  });

  it("aborts its pending request on unmount without starting apply or replaying the action", async () => {
    let complete: ((response: Response) => void) | undefined;
    vi.mocked(fetch).mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    const shown = show();
    fireEvent.click(screen.getByRole("switch"));
    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    const request = sentRequest();
    shown.unmount();
    expect(request.signal.aborted).toBe(true);
    await act(async () => complete?.(Response.json({})));
    expect(shown.refresh).not.toHaveBeenCalled();
    expect(shown.applySettings).not.toHaveBeenCalled();
    expect(fetch).toHaveBeenCalledOnce();
  });

  it.each(["success", "uncertain"])(
    "recovers from a hung metadata refresh after %s without replaying the action",
    async (outcome) => {
      vi.useFakeTimers();
      try {
        if (outcome === "uncertain") vi.mocked(fetch).mockRejectedValue(new TypeError("The response was lost."));
        const refresh = vi.fn((_signal?: AbortSignal) => new Promise<ContributionToggleControl | null>(() => {}));
        const applySettings = vi.fn(async () => {});
        render(<ContributionToggle control={control()} refresh={refresh} applySettings={applySettings} />);
        fireEvent.click(screen.getByRole("switch"));
        await act(async () => {
          await vi.advanceTimersByTimeAsync(0);
        });
        expect(refresh).toHaveBeenCalledOnce();
        expect(screen.getByRole("switch")).toBeDisabled();
        await act(async () => {
          await vi.advanceTimersByTimeAsync(15_001);
        });
        expect(screen.getByRole("switch")).not.toBeDisabled();
        expect(refresh.mock.calls[0]?.[0]?.aborted).toBe(true);
        expect(fetch).toHaveBeenCalledOnce();
        expect(applySettings).not.toHaveBeenCalled();
      } finally {
        vi.useRealTimers();
      }
    },
  );

  it.each(["https://evil.example/action", "/../restart", "//evil.example/action"])(
    "refuses an invalid host-built action path %s",
    (path) => {
      show(control({ enable: { call: { ...call("enable"), path } } }));
      expect(screen.getByRole("switch")).toBeDisabled();
      fireEvent.click(screen.getByRole("switch"));
      expect(fetch).not.toHaveBeenCalled();
    },
  );

  it("says Turning on… while the gesture runs, then the provider's short line", async () => {
    let complete: ((response: Response) => void) | undefined;
    vi.mocked(fetch).mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve;
        }),
    );
    show();
    fireEvent.click(screen.getByRole("switch"));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/^Turning on…$/));
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("switch")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText("Off")).not.toBeInTheDocument();
    await act(async () => complete?.(Response.json({})));
  });

  it("says Turning off… while switching a live feature off", async () => {
    vi.mocked(fetch).mockImplementation(() => new Promise(() => {}));
    show(control({ checked: true, requested: true, url: ORIGIN }));
    fireEvent.click(screen.getByRole("switch"));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent(/^Turning off…$/));
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(new URL(sentRequest().url).pathname).toBe("/api/example/disable");
  });

  it("shows one short problem line with Try again, the long text only in Details", async () => {
    const user = userEvent.setup();
    const long = "Tailscale is signed out on this computer.\nOpen Tailscale and sign in.";
    const { refresh } = show(
      control({ requested: true, problem: "Sign in to Tailscale, then try again.", explanation: long }),
    );
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("status")).toHaveTextContent(/^Sign in to Tailscale, then try again\.$/);
    expect(screen.getByText(/signed out on this computer/)).not.toBeVisible();
    await user.click(screen.getByText("Details"));
    expect(screen.getByText(/signed out on this computer/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(new URL(sentRequest().url).pathname).toBe("/api/example/enable");
  });

  it("shows no Details when the explanation only repeats the status line or the label", () => {
    const { unmount } = show(control({ status: "Sharing is off.", explanation: "Sharing is off" }));
    expect(screen.getByRole("status")).toHaveTextContent(/^Sharing is off\.$/);
    expect(screen.queryByText("Details")).toBeNull();
    unmount();
    const value = control({});
    show({ ...value, explanation: ` ${value.label.toUpperCase()}. ` });
    expect(screen.queryByText("Details")).toBeNull();
  });

  it("keeps Details when the explanation says more than the status line", () => {
    show(control({ status: "Sharing is off.", explanation: "Sharing is off. Switch it on to get a private URL." }));
    expect(screen.getByText("Details")).toBeInTheDocument();
  });

  it("offers Restart hz when the provider declares settings only a restart loads", async () => {
    const user = userEvent.setup();
    const expected = { "clock.zone": "Europe/Berlin" };
    const value = control({ requested: true, apply_settings: expected });
    const { applySettings } = show(value);
    expect(screen.getByRole("status")).toHaveTextContent(/^Restart hz to finish turning it on\.$/);
    await user.click(screen.getByRole("button", { name: "Restart hz" }));
    await waitFor(() => expect(applySettings).toHaveBeenCalledWith(expected, expect.any(AbortSignal)));
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows one short failure line; the server's whole message is in Details", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValue(
      Response.json(
        { error: "Tailscale did not answer. To see the current state, run: tailscale serve status." },
        { status: 400 },
      ),
    );
    show();
    await user.click(screen.getByRole("switch"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Could not finish turning it on\. Try again\.$/);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await user.click(screen.getByText("Details"));
    expect(screen.getByText(/Tailscale did not answer\. To see the current state/)).toBeVisible();
  });

  it("uses the provider's short status line and never a second one", () => {
    show(control({ requested: true, status: "Set up for another hz port." }));
    expect(screen.getAllByRole("status")).toHaveLength(1);
    expect(screen.getByRole("status")).toHaveTextContent(/^Set up for another hz port\.$/);
  });

  it("a failed turn-on falls back to Off with one line and Try again, which turns it on again", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ error: "The node is signed out." }, { status: 400 }));
    const { refresh } = show();
    await user.click(screen.getByRole("switch"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Could not finish turning it on\. Try again\.$/);
    await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "false");
    expect(screen.getByRole("switch")).toHaveAttribute("aria-busy", "false");
    expect(screen.getByText("Off")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(new URL(sentRequest(1).url).pathname).toBe("/api/example/enable");
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("a failed turn-off says so and Try again turns it off again", async () => {
    const user = userEvent.setup();
    vi.mocked(fetch).mockResolvedValueOnce(Response.json({ error: "Busy." }, { status: 409 }));
    show(control({ checked: true, requested: true, url: ORIGIN }));
    await user.click(screen.getByRole("switch"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/^Could not turn it off\. Try again\.$/);
    expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    expect(new URL(sentRequest(1).url).pathname).toBe("/api/example/disable");
  });

  it("Turning on… asks for Try again after the time limit instead of waiting forever", async () => {
    vi.useFakeTimers();
    try {
      show(control({ requested: true }));
      expect(screen.getByRole("status")).toHaveTextContent(/^Turning on…$/);
      expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
      act(() => {
        vi.advanceTimersByTime(PENDING_LIMIT_MS - 1);
      });
      expect(screen.getByRole("status")).toHaveTextContent(/^Turning on…$/);
      act(() => {
        vi.advanceTimersByTime(1);
      });
      expect(screen.getByRole("status")).toHaveTextContent(/^Could not finish turning it on\. Try again\.$/);
      expect(screen.getByRole("switch")).toHaveAttribute("aria-checked", "true");
      expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });

  it("the time limit starts again when the provider reports progress or the feature is live", () => {
    vi.useFakeTimers();
    try {
      const value = control({ requested: true });
      const view = show(value);
      act(() => {
        vi.advanceTimersByTime(PENDING_LIMIT_MS);
      });
      expect(screen.getByRole("status")).toHaveTextContent(/^Could not finish/);
      view.rerender(
        <ContributionToggle
          control={{ ...value, checked: true, url: ORIGIN }}
          refresh={view.refresh}
          applySettings={view.applySettings}
        />,
      );
      expect(screen.getByRole("status")).not.toHaveTextContent(/Could not finish/);
      expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("is accessible with pending status", async () => {
    const { container } = show(control({ requested: true }));
    await expectAccessible(container);
  });
});

/** The paths asked for so far. */
const asked = () => vi.mocked(fetch).mock.calls.map(([request]) => new URL((request as Request).url).pathname);

describe("authenticated URL copy", () => {
  it.each([
    ["https", "https://heinzel.team/open/#server="],
    ["scheme", "heinzel://connect?server="],
  ])("copies a credential-free %s app link for an approved workspace", async (style, prefix) => {
    vi.stubGlobal("heinzelDesktop", { workspaceLinkStyle: style });
    const user = userEvent.setup();
    const clipboard = vi.spyOn(navigator.clipboard, "writeText");
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    await user.click(screen.getByRole("button", { name: "Copy app link" }));
    expect(clipboard).toHaveBeenCalledExactlyOnceWith(prefix + encodeURIComponent(ORIGIN));
  });

  it("offers no app link for a different origin or a path with a credential fragment", () => {
    vi.stubGlobal("heinzelDesktop", { workspaceLinkStyle: "https" });
    const value = control({ checked: true, url: ORIGIN, sign_in_url: "https://other.tail-example.ts.net" });
    const { rerender, refresh, applySettings } = show(value);
    expect(screen.queryByRole("button", { name: "Copy app link" })).not.toBeInTheDocument();
    const invalid = `${ORIGIN}/#token=fixture`;
    rerender(
      <ContributionToggle control={{ ...value, url: invalid, sign_in_url: invalid }} {...{ refresh, applySettings }} />,
    );
    expect(screen.queryByRole("button", { name: "Copy app link" })).not.toBeInTheDocument();
  });

  it("offers Copy without Share when native sharing is unavailable", async () => {
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { share: undefined }));
    const user = userEvent.setup();
    const clipboard = vi.spyOn(navigator.clipboard, "writeText");
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    expect(screen.queryByRole("button", { name: "Share" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(clipboard).toHaveBeenCalledWith(`${ORIGIN}/#token=session-for-tests`);
  });

  it("shares the approved session URL directly from the click", async () => {
    const share = vi.fn(async () => {});
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { share }));
    const user = userEvent.setup();
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    expect(screen.queryByRole("button", { name: "Copy link" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Share" }));
    expect(share).toHaveBeenCalledWith({ url: `${ORIGIN}/#token=session-for-tests` });
    expect(asked()).toEqual(["/api/_web/link"]); // a token for the link, before the press; nothing on it
  });

  it("shares only the public URL when the sign-in origin is not approved", async () => {
    const share = vi.fn(async () => {});
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { share }));
    const user = userEvent.setup();
    show(control({ checked: true, url: ORIGIN, sign_in_url: "https://other.tail-example.ts.net" }));
    await user.click(screen.getByRole("button", { name: "Share" }));
    expect(share).toHaveBeenCalledWith({ url: `${ORIGIN}/` });
  });

  it("treats cancellation as a no-op and provides copy if sharing fails", async () => {
    const share = vi
      .fn()
      .mockRejectedValueOnce(new DOMException("Cancelled", "AbortError"))
      .mockRejectedValueOnce(new Error("private detail"))
      .mockRejectedValueOnce(new DOMException("Cancelled", "AbortError"));
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { share }));
    const user = userEvent.setup();
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    await user.click(screen.getByRole("button", { name: "Share" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy link" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Share" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not share the link; copy it instead.");
    expect(screen.getByRole("button", { name: "Copy link" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Share" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy link" })).toBeVisible();
  });

  it("shows the session URL with its token masked and copies the whole link", async () => {
    const user = userEvent.setup();
    const clipboard = vi.spyOn(navigator.clipboard, "writeText");
    localStorage.setItem("hz.device", "hzd_saved-device");
    const { container } = show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    expect(clipboard).not.toHaveBeenCalled();
    expect(container).not.toHaveTextContent("This link signs nobody in.");
    expect(container).toHaveTextContent(`${ORIGIN}/#token=••••••••`);
    expect(container.textContent).not.toContain("session-for-tests");
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(clipboard).toHaveBeenLastCalledWith(`${ORIGIN}/#token=session-for-tests`);
    expect(screen.queryByRole("button", { name: "Copy sign-in link" })).not.toBeInTheDocument();
    const link = screen.getByRole("link", { name: "Open" });
    expect(link).toHaveAttribute("href", `${ORIGIN}/#token=session-for-tests`);
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    // The URL is body text; Copy and Open close the pane in one bottom row under the divider, after it.
    const row = link.closest("[data-pane-actions]");
    expect(row).toHaveClass("border-t");
    expect(screen.getByRole("button", { name: "Copy link" }).closest("[data-pane-actions]")).toBe(row);
    const url = screen.getByText(`${ORIGIN}/#token=••••••••`);
    expect(url.compareDocumentPosition(row as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(asked()).toEqual(["/api/_web/link"]);
  });

  it("copies a link with a token of its own, so removing the device that uses it signs nobody else out", async () => {
    vi.mocked(fetch).mockImplementation(async () => Response.json({ token: "a-link-of-its-own" }));
    const user = userEvent.setup();
    const clipboard = vi.spyOn(navigator.clipboard, "writeText");
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    const open = screen.getByRole("link", { name: "Open" });
    await waitFor(() => expect(open).toHaveAttribute("href", `${ORIGIN}/#token=a-link-of-its-own`));
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(clipboard).toHaveBeenLastCalledWith(`${ORIGIN}/#token=a-link-of-its-own`);
  });

  it.each([
    ["Share", true],
    ["Copy link", false],
  ])("hands on nothing by %s until the link has a key of its own", async (name, shares) => {
    sessionStorage.setItem("hz.token", `waits-for-${name}`); // the link of the one before is remembered for a while
    let answer = (_: Response) => {};
    vi.mocked(fetch).mockImplementation(() => new Promise<Response>((resolve) => (answer = resolve)));
    const share = vi.fn(async (_: { url: string }) => {});
    vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { share: shares ? share : undefined }));
    const copy = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue();
    const user = userEvent.setup({ writeToClipboard: false });
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    const button = screen.getByRole("button", { name });
    expect(button).toBeDisabled();
    await user.click(button).catch(() => {}); // a pointer can't reach it
    expect([...share.mock.calls, ...copy.mock.calls]).toEqual([]);
    answer(Response.json({ token: "a-link-of-its-own" }));
    await waitFor(() => expect(button).toBeEnabled());
    await user.click(button);
    const link = `${ORIGIN}/#token=a-link-of-its-own`;
    expect(shares ? share.mock.calls : copy.mock.calls).toEqual([[shares ? { url: link } : link]]);
  });

  it("says why there can't be another link, and offers the address without a sign-in", async () => {
    sessionStorage.setItem("hz.token", "another-session"); // the link of the one before is remembered for a while
    vi.mocked(fetch).mockImplementation(async () =>
      Response.json({ error: "50 devices are signed in with links of their own." }, { status: 409 }),
    );
    show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    expect(await screen.findByRole("alert")).toHaveTextContent("50 devices are signed in with links of their own.");
    expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", `${ORIGIN}/`);
  });

  it("joins the surrounding pane's actions to Share and Open in one bottom row", () => {
    const value = control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN });
    const { container } = render(
      <ContributionToggle
        control={value}
        refresh={vi.fn(async () => value)}
        applySettings={vi.fn(async () => {})}
        actions={
          <PaneAction icon={ScrollText} onClick={() => {}}>
            Logs
          </PaneAction>
        }
      />,
    );
    expect(container.querySelectorAll("[data-pane-actions]")).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Logs" }).closest("[data-pane-actions]")).toBe(
      screen.getByRole("link", { name: "Open" }).closest("[data-pane-actions]"),
    );
  });

  it("shows only the public URL when the provider has not approved this host for sign-in", () => {
    const { container } = show(
      control({ checked: true, url: ORIGIN, sign_in_url: "https://other.tail-example.ts.net" }),
    );
    expect(container).toHaveTextContent(`${ORIGIN}/`);
    expect(container).not.toHaveTextContent("session-for-tests");
    expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", `${ORIGIN}/`);
  });

  it.each([
    ["a paired browser opened again", null, "hzd_device-fixture"],
    ["a page opened with its own key", "hzd_device-fixture", "hzd_device-fixture"],
    ["a page opened with another browser's key", "hzd_another", null],
  ])("puts no browser's key into a link and says so: %s", async (_, session, device) => {
    const user = userEvent.setup();
    const clipboard = vi.spyOn(navigator.clipboard, "writeText");
    sessionStorage.removeItem("hz.token");
    if (session) sessionStorage.setItem("hz.token", session);
    if (device) localStorage.setItem("hz.device", device);
    const { container } = show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    expect(container).toHaveTextContent("This link signs nobody in.");
    expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", `${ORIGIN}/`);
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(clipboard).toHaveBeenLastCalledWith(`${ORIGIN}/`);
    expect(screen.getByRole("button", { name: "Copy link" })).not.toHaveAttribute("title");
    expect(asked()).toEqual([]); // the host makes no link for a browser's key, so nobody asks for one
  });

  it.each([null, "https://evil.example", `${ORIGIN}/path`, `${ORIGIN}?token=guess`])(
    "refuses absent or nonmatching host approval %s",
    (approved) => {
      sessionStorage.removeItem("hz.token");
      localStorage.setItem("hz.device", "hzd_device-fixture");
      const { container } = show(control({ checked: true, url: ORIGIN, sign_in_url: approved }));
      expect(container).not.toHaveTextContent("hzd_device-fixture");
      expect(screen.getByRole("link", { name: "Open" })).toHaveAttribute("href", `${ORIGIN}/`);
    },
  );

  it("does not show a URL while readiness is unverified", () => {
    show(control({ requested: true, url: ORIGIN, sign_in_url: ORIGIN }));
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Copy/ })).not.toBeInTheDocument();
  });

  it("reports clipboard failure without showing the credential or claiming it was copied", async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("session-for-tests"));
    const { container } = show(control({ checked: true, url: ORIGIN, sign_in_url: ORIGIN }));
    await user.click(screen.getByRole("button", { name: "Copy link" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not copy the link.");
    expect(container.textContent).not.toContain("session-for-tests");
    expect(screen.getByRole("status")).not.toHaveTextContent("Copied");
  });
});
