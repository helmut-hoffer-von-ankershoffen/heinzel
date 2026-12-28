// Pause, resume, retire and restore inside the Heinzel (canvas boards Profile and Lifecycle, trust rules of
// FEASIBILITY 3). Pause narrows what the Heinzel does: it happens at once and offers Undo. Resume (and so Undo of a
// pause) widens it again: it opens the whole item first, and its one confirming press is the approval that hz checks
// with its own proof (`propose-schedule-control`, then the runner chat's confirm), never a call behind the person's
// back. Retire and Restore open a full confirmation too and are never bulk. Deleting for good (ADR 0148) asks
// one question of its own, the same as in the chat's menu.
import { useQueryClient } from "@tanstack/react-query";
import { Archive, ArchiveRestore, Pause, Play, Trash2, Undo2 } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { api, problem } from "@/api/client";
import type { components } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { DeleteForGood } from "@/heinzel/DeleteForGood";
import { t } from "@/i18n";
import { ConfirmDialog } from "../../heinzel/page/ConfirmDialog";
import { when } from "../../heinzel/page/when";

type Snapshot = components["schemas"]["SessionSnapshot"];
type Schedule = components["schemas"]["WakeScheduleView"];
type ChatSession = components["schemas"]["ChatSession"];
type Dialog = "resume" | "retire" | "restore" | "delete" | null;

async function result<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok || data === undefined) throw problem(response.status, error);
  return data;
}

/** The pending resume of exactly this schedule in a runner chat's actions, if hz proposed one. */
function resumeAction(chat: ChatSession | null, sessionId: string, schedule: Schedule) {
  return (chat?.actions ?? []).find(
    (action) =>
      action.status === "pending" &&
      action.module === "heinzel" &&
      action.operation === "schedule-control" &&
      action.arguments?.session_id === sessionId &&
      action.arguments?.action === "resume" &&
      action.arguments?.expected_revision === schedule.revision,
  );
}

type Prepared = { chat: string; action: string };

/**
 * Decline a prepared approval, so no pending resume is left behind for anyone to confirm later. Best effort: when hz
 * cannot be reached the approval stays pending, and it still runs only on a person's explicit confirmation.
 */
function declinePrepared(prepared: Prepared) {
  api
    .POST("/system/runner/chat/decline", { params: { query: { session: prepared.chat, action: prepared.action } } })
    .catch(() => undefined);
}

function ResumeDialog({
  name,
  sessionId,
  schedule,
  opener,
  onDone,
  onUncertain,
  onClose,
}: {
  name: string;
  sessionId: string;
  schedule: Schedule;
  opener: React.RefObject<HTMLElement | null>;
  onDone: (snapshot: Snapshot | null) => void;
  /** hz could not say whether the resume ran: the page reloads and says so, and never offers it again blind. */
  onUncertain: () => void;
  onClose: () => void;
}) {
  // The action the person confirmed: the only prepared approval that is never declined when its dialog goes away.
  const confirmed = useRef<string | null>(null);
  // The schedule as it was when the dialog opened: the approval is prepared for exactly that one, once.
  const [target] = useState(schedule);
  const [chat, setChat] = useState<ChatSession | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const action = resumeAction(chat, sessionId, target);
  // Opening the dialog asks hz to prepare the approval of exactly this schedule; nothing changes until Confirm.
  useEffect(() => {
    let live = true;
    // This run's own prepared approval: another run (a new schedule revision, StrictMode) declines only its own.
    let mine: Prepared | null = null;
    const decline = () => {
      if (mine && confirmed.current !== mine.action) declinePrepared(mine);
      mine = null;
    };
    // A fresh request each time the dialog opens: an earlier one was declined when its dialog went away.
    const request = crypto.randomUUID();
    void result(
      api.POST("/system/runner/chat/propose-schedule-control", {
        params: {
          query: {
            durable_session: sessionId,
            request_id: request,
            expected_revision: target.revision,
            action: "resume",
            expected_contract_version: target.contract_version,
            expected_preview_hash: target.preview_hash,
          },
        },
      }),
    ).then(
      (proposed) => {
        const prepared = resumeAction(proposed, sessionId, target);
        if (prepared) mine = { chat: proposed.id, action: prepared.id };
        if (live) setChat(proposed);
        else decline();
      },
      () => live && setFailed(true),
    );
    return () => {
      live = false;
      decline();
    };
  }, [sessionId, target]);
  const confirm = async () => {
    if (!chat || !action || busy) return;
    confirmed.current = action.id;
    setBusy(true);
    setFailed(false);
    try {
      const decided = await result(
        api.POST("/system/runner/chat/confirm", { params: { query: { session: chat.id, action: action.id } } }),
      );
      const outcome = decided.actions?.find((item) => item.id === action.id)?.status;
      if (outcome === "done") onDone(null);
      else if (outcome === "failed" || outcome === "declined") {
        setChat(decided);
        setFailed(true);
      } else onUncertain();
    } catch {
      onUncertain();
    } finally {
      setBusy(false);
    }
  };
  const next = when(schedule.next_wake);
  return (
    <ConfirmDialog
      title={t("page.resumeTitle", { name })}
      confirm={t("page.resumeConfirm", { name })}
      cancel={t("page.keepPaused")}
      opener={opener}
      busy={busy}
      ready={!!action}
      onConfirm={() => void confirm()}
      onCancel={onClose}
    >
      <p>{t("page.resumeWhat", { summary: schedule.summary })}</p>
      <p>{next ? t("page.resumeNext", { when: next }) : t("page.resumeNextSlot")}</p>
      <p className="text-muted-foreground">{t("page.resumeWhy")}</p>
      {!action && !failed && <p role="status">{t("page.resumePreparing")}</p>}
      {failed && <p role="alert">{t("page.lifecycleError")}</p>}
    </ConfirmDialog>
  );
}

/**
 * One `part` of it, for they stand in different places: `checkIn` where a check-in runs or is paused, `retire` last of
 * all that can be changed, and `restore` for a retired one, above what it did and at the foot of its chat. Deleting for
 * good stands with the last two, once.
 */
export type LifecyclePart = "checkIn" | "retire" | "restore";

export function LifecycleSection({ snapshot, part }: { snapshot: Snapshot; part: LifecyclePart }) {
  const client = useQueryClient();
  const navigate = useNavigate();
  const heading = useId();
  const { session_id: sessionId, name, schedule } = snapshot;
  const retired = snapshot.state === "retired";
  const [dialog, setDialog] = useState<Dialog>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [pausedHere, setPausedHere] = useState(false);
  const [uncertain, setUncertain] = useState(false);
  const opener = useRef<HTMLElement>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const settle = async (next: Snapshot | null) => {
    if (next) client.setQueryData(["heinzel", "session", sessionId], next);
    await Promise.all([
      client.invalidateQueries({ queryKey: ["heinzel", "session", sessionId] }),
      client.invalidateQueries({ queryKey: ["heinzel", "sessions"] }),
    ]);
    status.current?.focus();
  };
  const run = async (call: () => Promise<Snapshot>, after?: () => void) => {
    if (busy) return;
    setBusy(true);
    setFailed(false);
    try {
      const next = await call();
      after?.();
      // A closing dialog hands focus to what changed, not back to a button that may be gone.
      opener.current = status.current;
      setDialog(null);
      await settle(next);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  };
  const pause = (current: Schedule) =>
    run(
      () =>
        result(
          api.POST("/heinzel/schedule-control", {
            body: {
              session_id: sessionId,
              request_id: crypto.randomUUID(),
              expected_revision: current.revision,
              expected_contract_version: current.contract_version,
              action: "pause",
            },
          }),
        ),
      () => setPausedHere(true),
    );
  const lifecycle = (path: "/heinzel/retire" | "/heinzel/restore") =>
    run(() => result(api.POST(path, { body: { session_id: sessionId, request_id: crypto.randomUUID() } })));
  const open = (which: Dialog) => (event: React.MouseEvent<HTMLButtonElement>) => {
    opener.current = event.currentTarget;
    setDialog(which);
  };
  const [active, paused] = [schedule?.status === "active", schedule?.status === "paused"];
  const line =
    part === "restore"
      ? t("page.lifecycle.retired", { name })
      : part === "retire"
        ? t("page.lifecycle.retire", { name })
        : paused
          ? t(uncertain ? "page.resumeUncertain" : "page.lifecycle.paused", { name })
          : t("page.lifecycle.on", { name });
  if (retired !== (part === "restore") || (part === "checkIn" && !active && !paused)) return null;
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h2 id={heading} className="sr-only">
        {t(part === "checkIn" ? "page.lifecycle.checkIn" : part === "retire" ? "page.lifecycle" : "page.restore", {
          name,
        })}
      </h2>
      <p ref={status} tabIndex={-1} role="status" className="text-sm outline-none">
        {line}
      </p>
      <div className="flex flex-wrap gap-2">
        {part === "checkIn" && active && schedule && (
          <Button
            type="button"
            variant="outline"
            className="min-h-11"
            disabled={busy}
            onClick={() => void pause(schedule)}
          >
            <Pause aria-hidden />
            {t("page.pause")}
          </Button>
        )}
        {part === "checkIn" && paused && !uncertain && (
          <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={open("resume")}>
            {pausedHere ? <Undo2 aria-hidden /> : <Play aria-hidden />}
            {pausedHere ? t("page.undo") : t("page.resume")}
          </Button>
        )}
        {part === "restore" && (
          <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={open("restore")}>
            <ArchiveRestore aria-hidden />
            {t("page.restore", { name })}
          </Button>
        )}
        {part === "retire" && (
          <Button type="button" variant="outline" className="min-h-11" disabled={busy} onClick={open("retire")}>
            <Archive aria-hidden />
            {t("page.retire", { name })}
          </Button>
        )}
        {part !== "checkIn" && (
          <Button
            type="button"
            variant="outline"
            className="min-h-11 text-bad"
            disabled={busy}
            onClick={open("delete")}
          >
            <Trash2 aria-hidden />
            {t("gone.open", { name })}
          </Button>
        )}
      </div>
      {failed && !dialog && (
        <p role="alert" className="text-sm">
          {t("page.lifecycleError")}
        </p>
      )}
      {dialog === "delete" && (
        <DeleteForGood
          name={name}
          sessionId={sessionId}
          retired={retired}
          opener={opener}
          onClose={() => setDialog(null)}
          onGone={() => navigate("/heinzel", { replace: true })}
        />
      )}
      {dialog === "resume" && schedule && (
        <ResumeDialog
          name={name}
          sessionId={sessionId}
          schedule={schedule}
          opener={opener}
          onDone={(next) => {
            opener.current = status.current;
            setPausedHere(false);
            setUncertain(false);
            setDialog(null);
            void settle(next);
          }}
          onUncertain={() => {
            opener.current = status.current;
            setUncertain(true);
            setDialog(null);
            void settle(null);
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog === "retire" && (
        <ConfirmDialog
          title={t("page.retireTitle", { name })}
          confirm={t("page.retireConfirm", { name })}
          cancel={t("page.keep", { name })}
          opener={opener}
          busy={busy}
          onConfirm={() => void lifecycle("/heinzel/retire")}
          onCancel={() => setDialog(null)}
        >
          <p>{t("page.retireWhat", { name })}</p>
          <p>{t("page.retireKeeps", { name })}</p>
          {failed && <p role="alert">{t("page.lifecycleError")}</p>}
        </ConfirmDialog>
      )}
      {dialog === "restore" && (
        <ConfirmDialog
          title={t("page.restoreTitle", { name })}
          confirm={t("page.restoreConfirm", { name })}
          cancel={t("page.cancel")}
          opener={opener}
          busy={busy}
          onConfirm={() => void lifecycle("/heinzel/restore")}
          onCancel={() => setDialog(null)}
        >
          <p>{t("page.restoreWhat", { name })}</p>
          <p>{t("page.restoreRuns", { name })}</p>
          {failed && <p role="alert">{t("page.lifecycleError")}</p>}
        </ConfirmDialog>
      )}
    </section>
  );
}
