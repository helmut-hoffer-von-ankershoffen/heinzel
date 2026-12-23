// Building blocks every screen uses: a page header, loading and error states, empty states, copyable commands.
import { Check, Copy } from "lucide-react";
import { Activity, type ReactNode, useRef, useState } from "react";
import { ApiError, failedWorkspaceRead } from "@/api/client";
import { timedOut } from "@/api/deadline";
import { standing } from "@/api/standing";
import { RunCommandButton } from "@/components/CommandActions";
import { t } from "@/i18n";
import { clock } from "@/layout/agendaModel";
import { nativeWorkspaces } from "@/layout/titlebar";
import { ErrorScreen } from "./ErrorScreen";
import { Gnome } from "./Gnome";
import type { Age, HeinzelState } from "./heinzel";
import { Button } from "./ui/button";
import { Badge } from "./ui/card";

export function Page({
  title,
  intro,
  actions,
  children,
}: {
  title: string;
  intro?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-6 px-4 pt-4 pb-16 sm:px-8">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h1 className="sr-only">{title}</h1>
          {intro && <p className="max-w-2xl text-sm leading-relaxed text-muted-foreground">{intro}</p>}
        </div>
        {actions}
      </header>
      {children}
    </div>
  );
}

/** Loading and error states for one query; children render once there is data. */
export function Loaded<T>({
  query,
  children,
}: {
  query: { data?: T; error: Error | null; isPending: boolean; dataUpdatedAt?: number; refetch?: () => unknown };
  children: (data: T) => ReactNode;
}) {
  const { shown, since } = standing(query);
  // What was shown last, for the one place that conceals instead of unmounting; a refused read keeps no data itself.
  const last = useRef(query.data);
  if (query.data !== undefined) last.current = query.data;
  const error = query.error && <QueryFailure error={query.error} retry={query.refetch} />;
  if (last.current !== undefined && nativeWorkspaces()) {
    // A failed background read must not unmount the editor, nor take away what one is reading: only a refusal conceals
    // it, until a read succeeds. That the workspace is out of reach the app itself says, under the page.
    const outOfReach =
      !(query.error instanceof ApiError) && (timedOut(query.error) || failedWorkspaceRead(query.error));
    return (
      <>
        {since !== null && !outOfReach && <NotFresh since={since} />}
        <Activity mode={shown ? "visible" : "hidden"}>{children(last.current)}</Activity>
        {!shown && error}
      </>
    );
  }
  // Elsewhere one failed refresh keeps the page with its last data and says since when.
  if (shown && query.data !== undefined)
    return (
      <>
        {since !== null && <NotFresh since={since} />}
        {children(query.data)}
      </>
    );
  if (error) return error;
  return (
    <p role="status" className="text-sm text-muted-foreground">
      {t("state.loading")}
    </p>
  );
}

/** Over the content's corner and without a height of its own, so nothing jumps when a refresh fails or works again. */
export function NotFresh({ since }: { since: number }) {
  return (
    <div className="pointer-events-none sticky top-2 z-10 flex h-0 justify-center px-3">
      <p
        role="status"
        className="h-fit rounded-full border border-border bg-popover px-2.5 py-1 text-xs text-muted-foreground shadow-sm"
      >
        {t("view.notFresh", { time: clock(since, null) })}
      </p>
    </div>
  );
}

function QueryFailure({ error, retry }: { error: Error; retry?: () => unknown }) {
  if (error instanceof ApiError && error.status === 401) {
    // `hz ui` restarted, so this tab's token is stale: the link it printed now has a new one.
    return (
      <div role="alert" className="flex flex-col items-start gap-2 rounded-md border border-bad/40 p-3 text-sm">
        <p>{t("token.refused")}</p>
        <CopyCommand command="hz ui open" />
      </div>
    );
  }
  return (
    <ErrorScreen
      compact
      alert
      title={t("error.loadTitle")}
      message={`${t("state.error")} ${error.message}`}
      detail={error instanceof ApiError ? `ApiError ${error.status}` : error.name}
      onRetry={retry}
    />
  );
}

/** A command to copy, in a monospace box with a copy button. */
export function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(command);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  // On a narrow screen the buttons move below the command, which then wraps: it is never cut to "hz …".
  return (
    <span className="inline-flex max-w-full flex-wrap items-center gap-1 rounded-md border border-border bg-muted py-0.5 pr-0.5 pl-2">
      <code className="min-w-0 grow font-mono text-xs wrap-anywhere">{command}</code>
      <span className="ml-auto inline-flex shrink-0 items-center gap-1">
        <Button
          variant="ghost"
          size="sm"
          className="h-6 px-1.5"
          onClick={copy}
          aria-label={t("copy.aria", { command })}
          title={copied ? t("copy.done") : t("copy.label")}
        >
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          <span className="sr-only" aria-live="polite">
            {copied ? t("copy.done") : ""}
          </span>
        </Button>
        <RunCommandButton command={command} />
      </span>
    </span>
  );
}

/** A health sentence with its `quoted` commands set as code instead of showing the backticks. */
export function CodeText({ text }: Readonly<{ text: string }>) {
  // Splitting on a captured group puts what was quoted at the odd places; a lone backtick stays as written.
  return text.split(/`([^`]+)`/).map((part, index) =>
    index % 2 ? (
      // biome-ignore lint/suspicious/noArrayIndexKey: the parts of one fixed sentence never move
      <code key={index} className="font-mono wrap-anywhere">
        {part}
      </code>
    ) : (
      part
    ),
  );
}

/** An empty list: what is missing and the command that fills it; `gnome` adds a small scene beside the words. */
export function Empty({
  text,
  commands = [],
  gnome,
}: {
  text: string;
  commands?: string[];
  gnome?: { state?: HeinzelState; age?: Age };
}) {
  return (
    <div className="flex items-end gap-4 rounded-lg border border-dashed border-border p-6 text-sm">
      <div className="flex min-w-0 flex-1 flex-col items-start gap-2">
        <p className="text-muted-foreground">{text}</p>
        {commands.map((command) => (
          <CopyCommand key={command} command={command} />
        ))}
      </div>
      {gnome && <Gnome {...gnome} className="-mb-6 max-sm:hidden" />}
    </div>
  );
}

const statusTone = { up: "ok", degraded: "warn", down: "bad" } as const;
const statusMark = { up: "✔", degraded: "▲", down: "✖" } as const;

/** A health status as a word with a mark, never colour alone. */
export function StatusBadge({ status }: { status: "up" | "degraded" | "down" }) {
  return (
    <Badge tone={statusTone[status]}>
      <span aria-hidden className="mr-1">
        {statusMark[status]}
      </span>
      {t(`status.${status}`)}
    </Badge>
  );
}
