// What a Heinzel may use, on its page: a plain list. In its jobs nobody is there to ask, so each kind stands here with
// what it means and one press: to take it back at once, or to ask for it, which leads to the card in its chat with what
// is new (ADR 0194). In the chat it asks, and what it may always read there stands below (ADR 0193).
import { useId, useRef } from "react";
import { Button } from "@/components/ui/button";
import { ChatData } from "@/heinzel/page/ChatData";
import { KeptWords } from "@/heinzel/page/KeptWords";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";
import { accessWords, holds, nameOf, reading } from "./access";
import { accessIcon, ConnectButton, SourceNote, sourceOf } from "./Facts";
import { PlaceRows } from "./PlaceRows";
import { useAskAccess, useHeinzelJobs, useTakeBack } from "./queries";
import { type Access, DATA_KINDS, type DataKind, type HeinzelJobs, type May } from "./types";
import { together } from "./when";

function JobAccess({ sessionId, name, jobs, retired }: AccessProps & { jobs: HeinzelJobs }) {
  const title = useId();
  const top = useRef<HTMLHeadingElement>(null);
  const ask = useAskAccess(sessionId);
  const back = useTakeBack(sessionId);
  const openChat = useOpenChat();
  const { access, readable, home, sources = [] } = jobs;
  // What is not connected can't be given: it is named below, not offered. What it has already stays with its reason.
  const works = (data: DataKind) => readable.includes(data) && !sources.find((one) => one.data === data)?.problem;
  const possible = DATA_KINDS.filter(works).map(reading);
  // A Heinzel reads data or works in a folder, never both: beside a folder no kind of data is offered.
  const inFolder = access.may.some(({ kind }) => kind === "folder");
  const rows = [...access.may, ...(inFolder || retired ? [] : possible.filter((may) => !holds(access, may)))];
  // No job reads chat messages, also with a chat connected: Settings would not help.
  const missing = DATA_KINDS.filter((data) => data !== "messages" && !works(data) && !holds(access, reading(data)));
  const busy = ask.isPending || back.isPending;
  const failed = ask.error ?? back.error;
  const without = (may: May): Access => ({ may: access.may.filter((one) => nameOf(one) !== nameOf(may)) });
  const focus = () => top.current?.focus();
  const askFor = (next: Access) => {
    ask.reset();
    back.reset();
    ask.mutate(next, { onSuccess: () => openChat(sessionId) });
  };
  return (
    <div className="flex flex-col gap-2 text-sm">
      <h3 id={title} ref={top} tabIndex={-1} className="font-medium outline-none">
        {t("jobs.may.inJobs", { name })}
      </h3>
      {rows.length === 0 && <p className="text-muted-foreground">{t("jobs.may.nothing", { name })}</p>}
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
                      if (!on) return askFor({ may: [...access.may, may] });
                      ask.reset();
                      back.reset();
                      back.mutate(without(may), { onSuccess: focus });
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
      {!retired && !inFolder && <PlaceRows access={access} busy={busy} ask={askFor} />}
      {!retired && inFolder && <p className="text-muted-foreground">{t("jobs.may.folderOnly")}</p>}
      {!retired && !inFolder && jobs.folders && (
        <p className="text-muted-foreground">{t("jobs.may.folderAsk", { name })}</p>
      )}
      {!retired && !inFolder && missing.length > 0 && (
        <p className="text-muted-foreground">
          {t("jobs.may.notYet", { name, kinds: together(missing.map((data) => t(`jobs.may.kind.${data}`))) })}
        </p>
      )}
    </div>
  );
}

type AccessProps = { sessionId: string; name: string; retired: boolean };

/** `bare`: below a line that names it already. */
export function AccessSection({ bare = false, ...props }: AccessProps & { bare?: boolean }) {
  const { sessionId, name } = props;
  const heading = useId();
  const jobs = useHeinzelJobs(sessionId).data;
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-4">
      <h2 id={heading} className={bare ? "text-sm font-medium" : "text-base font-semibold"}>
        {t("jobs.may.title", { name })}
      </h2>
      {jobs && <JobAccess {...props} jobs={jobs} />}
      <ChatData sessionId={sessionId} name={name} />
      <KeptWords sessionId={sessionId} name={name} />
    </section>
  );
}
