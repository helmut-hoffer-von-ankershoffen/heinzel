// "Helps with my day, the choir": what it is there for, in the person's words. It gives no right to anything (ADR 0194).
import { Check, PencilLine, X } from "lucide-react";
import { type FormEvent, useId, useRef } from "react";
import { flushSync } from "react-dom";
import { useUnsaved } from "@/chat/inside/unsaved";
import { StableTextarea } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { useSetRole } from "@/heinzel/jobs/queries";
import { MAX_ROLE } from "@/heinzel/jobs/types";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { useField } from "./useField";

/** "My day, the choir" goes on after "Helps with" with a small letter; "Tells you the time." is a sentence of its own. */
function afterHelps(role: string): string | null {
  if (/^\p{Ll}/u.test(role)) return role;
  return /^(My|The|Our|Your|An?|All|Everything|Anything|Whatever)\b/.test(role)
    ? role.charAt(0).toLowerCase() + role.slice(1)
    : null;
}

export function HelpsWith({
  sessionId,
  name,
  role,
  fixed,
}: {
  sessionId: string;
  name: string;
  role: string;
  fixed: boolean;
}) {
  const id = useId();
  const { open: editing, typed, text: words, begin, type, close } = useField(role);
  useUnsaved(editing && words !== role);
  const saw = useRef(role);
  const save = useSetRole(sessionId);
  const field = useRef<HTMLTextAreaElement>(null);
  const pane = useRef<HTMLFormElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  usePaneFocus({ open: editing, pane, opener, onClose: close, into: "none" });
  const label = (
    <span id={id} className="text-sm text-foreground/80 @lg:text-base">
      {t(fixed ? "page.helped" : "page.helps")}
    </span>
  );
  const goesOn = afterHelps(role);
  const open = () => {
    save.reset();
    flushSync(begin);
    field.current?.focus();
  };
  if (!editing)
    return role ? (
      <div className="flex items-start gap-1">
        <p className="min-w-0 py-1 text-base whitespace-pre-wrap [overflow-wrap:anywhere] pointer-coarse:py-2.5">
          {goesOn && <>{label} </>}
          {goesOn ?? role}
        </p>
        {!fixed && (
          <Button
            ref={opener}
            type="button"
            variant="ghost"
            size="icon"
            className="shrink-0 pointer-coarse:size-11"
            aria-label={t("page.helps.change", { name })}
            title={t("page.helps.change", { name })}
            onClick={open}
          >
            <PencilLine aria-hidden />
          </Button>
        )}
      </div>
    ) : fixed ? null : (
      <Button
        ref={opener}
        type="button"
        className="h-auto min-h-11 self-start whitespace-normal text-left"
        onClick={open}
      >
        <PencilLine aria-hidden />
        {t("page.helps.say", { name })}
      </Button>
    );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (save.isPending) return;
    if (words === role) return close();
    save.mutate(
      { role: words.trim(), saw: save.isError ? role : saw.current }, // a refusal has shown the words of now
      { onSuccess: close },
    );
  };
  return (
    <form ref={pane} onSubmit={submit} className="flex w-full min-w-0 flex-col gap-1.5">
      {label}
      <div className="flex items-start gap-1.5">
        <StableTextarea
          ref={field}
          aria-labelledby={id}
          value={words}
          maxLength={MAX_ROLE}
          rows={1}
          grows
          placeholder={t("page.helps.hint")}
          onValue={(next) => {
            if (!typed) saw.current = role; // the words on the screen when somebody begins are what they write over
            type(next);
          }}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            event.currentTarget.form?.requestSubmit();
          }}
          className="min-h-11 min-w-0 flex-1 resize-none rounded-lg border border-border bg-input px-3 py-2.5 text-base"
        />
        {words !== role && (
          <Button
            type="submit"
            size="icon"
            className="size-11 shrink-0"
            disabled={save.isPending}
            aria-label={t("page.save")}
            title={t("page.save")}
          >
            <Check aria-hidden />
          </Button>
        )}
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-11 shrink-0"
          aria-label={t("page.cancel")}
          title={t("page.cancel")}
          onClick={close}
        >
          <X aria-hidden />
        </Button>
      </div>
      {save.isError && (
        <p role="alert" className="text-sm">
          {reasonOf(save.error)}
        </p>
      )}
    </form>
  );
}
