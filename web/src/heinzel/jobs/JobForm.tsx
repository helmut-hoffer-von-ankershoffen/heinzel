// "Give it a job" and "Change": four short steps, one thing each, a full sheet on a phone. The last step is the card
// itself with its Yes, so there is no second question. What is typed stays through a reload; leaving with text in it asks
// once. A native modal <dialog>, as ConfirmDialog: the page behind it is inert and Escape leaves.
import { ArrowLeft, ArrowRight, Check, X } from "lucide-react";
import { type RefObject, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal, flushSync } from "react-dom";
import type { HeinzelLook } from "@/components/heinzel";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { t } from "@/i18n";
import { type Draft, draftOf, emptyDraft, jobOf, keepDraft, keptDraft, problemsOf } from "./draft";
import { JobAsks, reasonOf } from "./JobAsks";
import { MayStep, WhatStep, WhenStep } from "./JobFormSteps";
import { useAskJob, useHeinzelJobs } from "./queries";
import type { HeinzelJob } from "./types";

const STEPS = ["what", "when", "may", "look"] as const;
const LOOK = 3;

const written = ({ job_id: _, ...draft }: Draft) => JSON.stringify(draft);

export function JobForm({
  sessionId,
  name,
  look,
  job,
  opener,
  onClose,
}: {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** The job to change; null for a new one. */
  job: HeinzelJob | null;
  /** Where the keyboard goes when the form closes. */
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  const title = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const head = useRef<HTMLHeadingElement>(null);
  const leaveButton = useRef<HTMLButtonElement>(null);
  const jobId = job?.job_id ?? null;
  const [start] = useState(() => (job ? draftOf(job) : emptyDraft()));
  const [{ draft, step }, setForm] = useState(() => keptDraft(sessionId, jobId) ?? { draft: start, step: 0 });
  const [checked, setChecked] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [asked, setAsked] = useState<string | null>(null);
  const [answered, setAnswered] = useState<boolean | null>(null);
  const askJob = useAskJob(sessionId);
  const jobs = useHeinzelJobs(sessionId);
  const problems = checked ? problemsOf(draft, step) : {};
  const dirty = asked === null && written(draft) !== written(start);
  useEffect(() => {
    keepDraft(sessionId, jobId, dirty ? { draft, step } : null);
  }, [sessionId, jobId, draft, step, dirty]);
  useLayoutEffect(() => {
    const element = dialog.current;
    if (!element) return;
    if (!element.open) element.showModal();
    head.current?.focus();
    return () => {
      if (element.open) element.close();
      opener.current?.focus();
    };
  }, [opener]);
  const go = (next: number) => {
    setChecked(false);
    setForm({ draft, step: next });
    if (body.current) body.current.scrollTop = 0;
    // A screen reader hears the new step; the keyboard starts at its top.
    head.current?.focus();
  };
  /** The focus comes with the change, not a frame later: by then the person may type in the next field. */
  const focusOn = (field: string) => body.current?.querySelector<HTMLElement>(field)?.focus();
  const change = (next: Draft, place?: string) => {
    if (!place) {
      setForm({ draft: next, step });
      return;
    }
    flushSync(() => setForm({ draft: next, step }));
    focusOn(`[data-place="${place}"]`);
  };
  const forward = () => {
    if (askJob.isPending) return;
    if (Object.keys(problemsOf(draft, step)).length > 0) {
      flushSync(() => setChecked(true));
      focusOn('[aria-invalid="true"], [data-invalid] input');
      return;
    }
    if (step < LOOK - 1) {
      go(step + 1);
      return;
    }
    askJob.mutate(
      { job: jobOf(draft) },
      {
        onSuccess: (ask) => {
          setAnswered(null);
          setAsked(ask.ask_id);
          go(LOOK);
        },
      },
    );
  };
  const back = () => {
    askJob.reset();
    setAsked(null);
    go(step - 1);
  };
  const leave = () => {
    if (askJob.isPending) return;
    if (dirty) setLeaving(true);
    else onClose();
  };
  const now = STEPS[step] ?? "what";
  const props = { draft, readable: jobs.data?.readable ?? [], problems, onChange: change };
  return (
    <>
      {createPortal(
        <dialog
          ref={dialog}
          aria-labelledby={title}
          className="viewport-overlay viewport-sheet fixed z-(--layer-modal) m-0 flex max-h-none max-w-none items-center justify-center border-0 bg-transparent text-foreground backdrop:bg-black/50"
          onCancel={(event) => {
            event.preventDefault();
            leave();
          }}
        >
          <form
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              if (step < LOOK) forward();
            }}
            className="flex h-full max-h-full w-full flex-col overflow-hidden bg-popover sm:h-auto sm:w-[min(36rem,100%)] sm:rounded-xl sm:border sm:border-border sm:shadow-2xl"
          >
            <header className="flex items-start gap-2 p-4 pb-2">
              <div className="min-w-0 flex-1">
                <p className="text-xs text-muted-foreground">
                  {t("jobs.form.step", { step: step + 1, count: STEPS.length })}
                </p>
                <h2
                  id={title}
                  ref={head}
                  tabIndex={-1}
                  className="mt-1 font-semibold outline-none [overflow-wrap:anywhere]"
                >
                  {t(`jobs.form.head.${now}`, { name })}
                </h2>
              </div>
              <div data-pane-chrome="">
                <PaneAction ref={leaveButton} ghost icon={X} onClick={leave}>
                  {t("jobs.form.close")}
                </PaneAction>
              </div>
            </header>
            <div ref={body} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-4 pb-4 [&>*]:shrink-0">
              {now === "what" && <WhatStep {...props} />}
              {now === "when" && <WhenStep {...props} />}
              {now === "may" && <MayStep {...props} />}
              {now === "look" && asked && (
                <>
                  <JobAsks sessionId={sessionId} name={name} look={look} only={asked} onAnswered={setAnswered} />
                  {answered === null && <p className="text-xs text-muted-foreground">{t("jobs.form.staysOpen")}</p>}
                </>
              )}
              {askJob.isError && (
                <p role="alert" className="text-sm">
                  {reasonOf(askJob.error)}
                </p>
              )}
            </div>
            <PaneActions align="end" words="all" className="mt-0 px-4 py-3">
              {step > 0 && answered !== true && (
                <PaneAction icon={ArrowLeft} onClick={back} disabled={askJob.isPending}>
                  {t("jobs.form.back")}
                </PaneAction>
              )}
              {step < LOOK && (
                <PaneAction icon={ArrowRight} primary type="submit" disabled={askJob.isPending}>
                  {t("jobs.form.next")}
                </PaneAction>
              )}
              {step === LOOK && answered !== null && (
                <PaneAction icon={Check} primary onClick={onClose}>
                  {t("jobs.form.done")}
                </PaneAction>
              )}
            </PaneActions>
          </form>
        </dialog>,
        document.body,
      )}
      {leaving && (
        <ConfirmDialog
          title={t("jobs.form.leaveTitle")}
          confirm={t("jobs.form.leave")}
          cancel={t("jobs.form.stay")}
          opener={leaveButton}
          destructive
          onCancel={() => setLeaving(false)}
          onConfirm={() => {
            keepDraft(sessionId, jobId, null);
            setLeaving(false);
            onClose();
          }}
        >
          <p>{t("jobs.form.leaveMeans")}</p>
        </ConfirmDialog>
      )}
    </>
  );
}
