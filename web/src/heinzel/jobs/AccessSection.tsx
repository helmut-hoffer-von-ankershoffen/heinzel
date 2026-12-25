// What a Heinzel may use, on its page: a plain list. In its jobs nobody is there to ask, so each kind stands here with
// what it means and one press: to take it back at once, or to ask for it, which shows the card with what is new
// (ADR 0194). In the chat it asks, and what it may always read there stands below (ADR 0193).
import { useId, useRef } from "react";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { ChatData } from "@/heinzel/page/ChatData";
import { t } from "@/i18n";
import { accessWords, holds, nameOf } from "./access";
import { accessIcon, ConnectButton, SourceNote, sourceOf } from "./Facts";
import { JobAsks, reasonOf } from "./JobAsks";
import { useAskAccess, useHeinzelJobs, useTakeBack } from "./queries";
import { type Access, DATA_KINDS, type DataKind, type HeinzelJobs, type May } from "./types";
import { together } from "./when";

function JobAccess({ sessionId, name, jobs, retired }: AccessProps & { jobs: HeinzelJobs }) {
  const title = useId();
  const top = useRef<HTMLHeadingElement>(null);
  const ask = useAskAccess(sessionId);
  const back = useTakeBack(sessionId);
  const { access, readable, home, sources = [] } = jobs;
  // What is not connected can't be given: it is named below, not offered. What it has already stays with its reason.
  const works = (data: DataKind) => readable.includes(data) && !sources.find((one) => one.data === data)?.problem;
  const possible = DATA_KINDS.filter(works).map((data): May => ({ kind: "read", data }));
  // A Heinzel reads data or works in a folder, never both: beside a folder no kind of data is offered.
  const inFolder = access.may.some(({ kind }) => kind === "folder");
  const rows = [...access.may, ...(inFolder || retired ? [] : possible.filter((may) => !holds(access, may)))];
  const missing = DATA_KINDS.filter((data) => !works(data) && !holds(access, { kind: "read", data }));
  const busy = ask.isPending || back.isPending;
  const failed = ask.error ?? back.error;
  const without = (may: May): Access => ({ may: access.may.filter((one) => nameOf(one) !== nameOf(may)) });
  const focus = () => top.current?.focus();
  return (
    <div className="flex flex-col gap-2 text-sm">
      <h3 id={title} ref={top} tabIndex={-1} className="font-medium outline-none">
        {t("jobs.may.inJobs")}
      </h3>
      {rows.length === 0 && <p className="text-muted-foreground">{t("jobs.may.nothing")}</p>}
      {rows.length > 0 && (
        <ul
          aria-labelledby={title}
          className="flex flex-col divide-y divide-border rounded-lg border border-border px-3"
        >
          {rows.map((may) => {
            const Icon = accessIcon(may);
            const on = holds(access, may);
            const words = accessWords(may, home);
            const kind = may.kind === "read" ? t(`jobs.may.kind.${may.data}`) : "";
            const label = on ? t("jobs.may.takeLabel", { words }) : t("jobs.may.letLabel", { kind });
            return (
              <li key={nameOf(may)} data-row-actions="" className="flex min-h-11 items-center gap-3 py-2">
                <Icon aria-hidden className="size-4 shrink-0" />
                <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                  {on ? words : t(`jobs.may.not.${may.kind === "read" ? may.data : "folder"}`)}
                  <SourceNote may={may} home={home} source={sourceOf(may, sources)} />
                </span>
                {!retired && (
                  <Button
                    type="button"
                    data-pane-action
                    aria-label={label}
                    disabled={busy}
                    onClick={() => {
                      ask.reset();
                      back.reset();
                      if (on) back.mutate(without(may), { onSuccess: focus });
                      else ask.mutate({ may: [...access.may, may] }, { onSuccess: focus });
                    }}
                  >
                    {t(on ? "jobs.may.take" : "jobs.may.let")}
                  </Button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {!retired && (
        <div className="empty:hidden">
          <ConnectButton may={access.may} sources={sources} />
        </div>
      )}
      {back.isSuccess && <p role="status">{t("jobs.may.taken", { name })}</p>}
      {failed && <p role="alert">{reasonOf(failed)}</p>}
      {!retired && inFolder && <p className="text-muted-foreground">{t("jobs.may.folderOnly")}</p>}
      {!retired && !inFolder && missing.length > 0 && (
        <p className="text-muted-foreground">
          {t("jobs.may.notYet", { kinds: together(missing.map((data) => t(`jobs.may.kind.${data}`))) })}
        </p>
      )}
    </div>
  );
}

type AccessProps = { sessionId: string; name: string; retired: boolean };

export function AccessSection({ look, ...props }: AccessProps & { look: HeinzelLook }) {
  const { sessionId, name, retired } = props;
  const heading = useId();
  const jobs = useHeinzelJobs(sessionId).data;
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-4">
      <h2 id={heading} className="text-base font-semibold">
        {t("jobs.may.title")}
      </h2>
      {/* The question stands above the list, where the keyboard is after the press that asked it. */}
      {!retired && <JobAsks sessionId={sessionId} name={name} look={look} about="access" />}
      {jobs && <JobAccess {...props} jobs={jobs} />}
      <ChatData sessionId={sessionId} />
    </section>
  );
}
