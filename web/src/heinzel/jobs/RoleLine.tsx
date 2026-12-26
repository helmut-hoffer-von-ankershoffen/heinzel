// What the Heinzel is there for, in the person's words: one text they can change. It gives no right to anything.
import { Check, PencilLine, X } from "lucide-react";
import { type FormEvent, type RefObject, useId, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { reasonOf } from "./JobAsks";
import { useSetRole } from "./queries";
import { Saved } from "./Saved";

/** As long as a role may be: `MAX_ROLE` in `_job_models.py`. */
export const MAX_ROLE = 2000;

export function RoleLine({
  sessionId,
  name,
  role,
  heading,
}: {
  sessionId: string;
  name: string;
  role: string;
  heading: RefObject<HTMLHeadingElement | null>;
}) {
  const title = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const saw = useRef(role);
  const save = useSetRole(sessionId);
  const field = useRef<HTMLTextAreaElement>(null);
  const done = () => {
    setDraft(null);
    heading.current?.focus();
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (draft === null || save.isPending) return;
    save.mutate(
      { role: draft.trim(), saw: save.isError ? role : saw.current }, // a refusal has shown the words of now
      { onSuccess: done },
    );
  };
  return (
    <section aria-labelledby={title} className="flex flex-col gap-2">
      <h2 id={title} ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
        {t("jobs.role.title", { name })}
      </h2>
      <p role="status" className="text-sm empty:hidden">
        {draft === null && save.isSuccess && <Saved />}
      </p>
      {draft === null ? (
        <>
          {role ? (
            <p className="text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">{role}</p>
          ) : (
            <p className="text-sm text-muted-foreground">{t("jobs.role.none")}</p>
          )}
          <Button
            type="button"
            data-pane-action
            className="self-start"
            aria-label={t(role ? "jobs.role.changeLabel" : "jobs.role.say", { name })}
            onClick={() => {
              save.reset();
              saw.current = role;
              flushSync(() => setDraft(role));
              field.current?.focus();
            }}
          >
            <PencilLine aria-hidden />
            {t(role ? "jobs.change" : "jobs.role.say", { name })}
          </Button>
        </>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-2">
          <textarea
            ref={field}
            aria-labelledby={title}
            value={draft}
            maxLength={MAX_ROLE}
            rows={3}
            onChange={(event) => setDraft(event.target.value)}
            className="w-full rounded-lg border border-border bg-card p-3 text-sm"
          />
          <p className="text-xs text-muted-foreground">{t("jobs.role.help")}</p>
          {save.isError && (
            <p role="alert" className="text-sm">
              {reasonOf(save.error)}
            </p>
          )}
          <PaneActions align="end" words="all" className="mt-0">
            <PaneAction icon={X} onClick={done}>
              {t("jobs.cancel")}
            </PaneAction>
            <PaneAction icon={Check} primary type="submit" disabled={save.isPending}>
              {t("jobs.save")}
            </PaneAction>
          </PaneActions>
        </form>
      )}
    </section>
  );
}
