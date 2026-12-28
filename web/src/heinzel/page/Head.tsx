// The top of a Heinzel's page: its picture, which is pressed to change its look, its name, what a Heinzel is, and what
// this one helps with. While the look is being changed, the hat, beard, shirt and legs of the picture can be pressed too.
import { Check, PencilLine, Shuffle, Undo2, X } from "lucide-react";
import { type FormEvent, type ReactNode, type RefObject, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { components } from "@/api/schema";
import { Button } from "@/components/ui/button";
import { type Activity, activityPose } from "@/heinzel/activity";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { Figure, LookFigure, LookParts, type PartId } from "@/heinzel/LookEditor";
import { MoodLine } from "@/heinzel/MoodLine";
import { type HeinzelMood, knownMood } from "@/heinzel/mood";
import { surpriseLook } from "@/heinzel/surprise";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { HelpsWith } from "./HelpsWith";
import { BornAndHome } from "./LifeSoFar";
import { SuggestedLook } from "./SuggestedLook";
import { type ProfileSaving, useProfile } from "./useProfile";

type Snapshot = components["schemas"]["SessionSnapshot"];

/** Its name as the page's heading, and a field in its place while it is being changed. */
function Name({
  profile: { shown, change },
  heading,
  fixed,
}: {
  profile: ProfileSaving;
  heading: RefObject<HTMLHeadingElement | null>;
  fixed: boolean;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  const pane = useRef<HTMLFormElement>(null);
  const done = () => {
    flushSync(() => setDraft(null));
    heading.current?.focus();
  };
  usePaneFocus({ open: draft !== null, pane, onClose: done, into: "none" });
  if (draft === null)
    return (
      <div className="flex min-w-0 items-center gap-1">
        <h1
          ref={heading}
          tabIndex={-1}
          data-focus-quiet=""
          className="min-w-0 text-2xl font-semibold outline-none [overflow-wrap:anywhere]"
        >
          {shown.name}
        </h1>
        {!fixed && (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="shrink-0 pointer-coarse:size-11"
            aria-label={t("page.name.change")}
            title={t("page.name.change")}
            onClick={() => {
              flushSync(() => setDraft(shown.name));
              field.current?.select();
            }}
          >
            <PencilLine aria-hidden />
          </Button>
        )}
      </div>
    );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim()) return;
    change({ ...shown, name: draft.trim() });
    done();
  };
  return (
    <form ref={pane} onSubmit={submit} className="flex w-full max-w-md items-center gap-1.5">
      <input
        ref={field}
        aria-label={t("page.nameLabel")}
        value={draft}
        maxLength={100}
        autoComplete="off"
        onChange={(event) => setDraft(event.target.value)}
        className="h-11 min-w-0 flex-1 rounded-lg border border-border bg-input px-3 text-xl font-semibold"
      />
      <Button type="submit" size="icon" className="size-11 shrink-0" aria-label={t("page.save")} title={t("page.save")}>
        <Check aria-hidden />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        className="size-11 shrink-0"
        aria-label={t("page.cancel")}
        title={t("page.cancel")}
        onClick={done}
      >
        <X aria-hidden />
      </Button>
    </form>
  );
}

export function Head({
  snapshot,
  jobs,
  activity,
  mood,
  heading,
  children,
}: {
  snapshot: Snapshot;
  jobs: HeinzelJobs | undefined;
  activity: Activity | undefined;
  mood: HeinzelMood | null | undefined;
  heading: RefObject<HTMLHeadingElement | null>;
  /** What keeps it from working. */
  children?: ReactNode;
}) {
  const { session_id: sessionId } = snapshot;
  const retired = snapshot.state === "retired";
  const profile = useProfile(snapshot);
  const [part, setPart] = useState<PartId | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const { shown, change, undo, canUndo, failed, state } = profile;
  const { name, appearance } = shown;
  const pose = retired ? "asleep" : activityPose(activity, true);
  const face = { look: appearance, state: pose, mood: retired ? undefined : knownMood(mood) };
  return (
    <header className="flex flex-col gap-4">
      {/* While the look is changed, as high as the highest figure (old, with an umbrella): what is below stays in its place. */}
      <div className={cn("flex items-start gap-4 sm:gap-6", part && !retired && "min-h-69")}>
        {retired ? (
          <Figure name={name} {...face} className="w-24 sm:w-36" />
        ) : part ? (
          <LookFigure name={name} {...face} part={part} onPart={setPart} />
        ) : (
          <Button
            ref={opener}
            type="button"
            variant="ghost"
            className="h-auto shrink-0 flex-col gap-1.5 rounded-2xl p-1"
            onClick={() => setPart("hat")}
          >
            <Figure {...face} className="w-24 sm:w-36" />
            <span className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-border bg-card px-2.5">
              <PencilLine aria-hidden />
              {t("page.look")}
            </span>
          </Button>
        )}
        <div className="flex min-w-0 flex-1 flex-col gap-1 pt-2 sm:pt-6">
          <Name profile={profile} heading={heading} fixed={retired} />
          <p className="text-sm text-foreground/80 sm:text-base">
            {t(retired ? "page.who.retired" : "page.who", { name })}
          </p>
          {jobs && (jobs.role || (!retired && jobs.jobs.length > 0)) && (
            <HelpsWith sessionId={sessionId} name={name} role={jobs.role} fixed={retired} />
          )}
          <BornAndHome sessionId={sessionId} />
          {!retired && <MoodLine mood={mood} />}
          {/* The place for its tags. */}
        </div>
      </div>
      {part && !retired && (
        <section
          aria-label={t("page.look")}
          className="flex flex-col gap-3 rounded-xl border border-border bg-card px-3 pt-1 pb-3"
        >
          <LookParts
            look={appearance}
            part={part}
            onPart={setPart}
            onLook={(next) => change({ name, appearance: next })}
          />
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              className="min-h-11"
              onClick={() => change({ name, appearance: surpriseLook(appearance) })}
            >
              <Shuffle aria-hidden />
              {t("meet.surprise")}
            </Button>
            <Button
              type="button"
              className="min-h-11"
              onClick={() => {
                flushSync(() => setPart(null));
                opener.current?.focus();
              }}
            >
              <Check aria-hidden />
              {t("page.look.done")}
            </Button>
          </div>
        </section>
      )}
      <div className="flex flex-wrap items-center gap-2 text-sm empty:hidden">
        {/* Before the words, which change with each press: the button stays under the finger. */}
        {canUndo && (
          <Button type="button" variant="ghost" className="min-h-11" onClick={undo}>
            <Undo2 aria-hidden />
            {t("page.undo")}
          </Button>
        )}
        {failed && <p role="alert">{failed}</p>}
        {state && <p role="status">{t(state === "undone" ? "page.undone" : "jobs.save.saved")}</p>}
      </div>
      {children}
      {!retired && <SuggestedLook snapshot={snapshot} onUse={change} />}
    </header>
  );
}
