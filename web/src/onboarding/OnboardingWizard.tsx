// The first-run wizard. The same persisted profile used by Doctor unlocks optional steps and dismissal.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, ChevronsRight, Play, X } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { api, type SchemaProfile, unwrap } from "@/api/client";
import { useConfig, useHeinzelSessions, useProfile, useSetSetting, useSetting } from "@/api/queries";
import { MeetHeinzel } from "@/chat/MeetHeinzel";
import { runCommand } from "@/components/CommandActions";
import { Gnome } from "@/components/Gnome";
import { OperationDialog } from "@/components/OperationDialog";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { TEAM_SHORT_NAME_KEY, useTeamShortName } from "@/features/team/shortName";
import { type MessageKey, t } from "@/i18n";
import { OnThisMacOffer } from "@/layout/OnThisMac";
import { toToml } from "@/layout/settingSchema";
import { ThemePreviews } from "@/layout/ThemePreviews";
import { TimeZonePicker } from "@/layout/TimeZonePicker";
import { useSearchParams } from "@/lib/address";
import { isLocalServer } from "@/lib/browser";
import { DAEMON_INSTALL } from "@/lib/operationCalls";
import { requestOperation } from "@/lib/operationRun";
import { ownZone } from "@/lib/ownZone";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { nativeNotices, notificationStateKey, setDesktop, useDesktopState } from "@/notifications/desktop";
import { NotificationTest } from "@/notifications/NotificationTest";
import { unreachableError } from "@/splash/store";
import {
  keepProfileComplete,
  loadProgress,
  type Progress,
  profileWasComplete,
  publishOnboardingOpen,
  ROLES,
  STEPS,
  type StepId,
  saveProgress,
  setupIncomplete,
  wizardOpen,
} from "./progress";

/** The wizard where the Shell mounts it: open while `?onboarding` is in the URL, or by itself on a first run. */
/** How long the first profile read may take before an unknown profile gates the app. */
const FIRST_READ_GRACE_MS = 400;

export function Onboarding() {
  const [params, setParams] = useSearchParams();
  const profile = useProfile();
  const client = useQueryClient();
  const [temporarilyHidden, setTemporarilyHidden] = useState(false);
  const [progress, setProgress] = useState(loadProgress);
  const [checking, setChecking] = useState(false);
  const asked = params.has("onboarding");
  const first = setupIncomplete(profile.data);
  // No answer yet is not proof of a complete profile. Do not reset saved progress while the first read is pending.
  const unknown = profile.data === undefined;
  const unfinished = !progress.closed && (progress.step !== "you" || progress.visited.length > 0);
  // Answering the required step shouldn't close the wizard while the person is still using it.
  const [auto, setAuto] = useState(false);
  // A healthy profile answers within moments; gating before that would flash the wizard over every page load.
  // Someone hz knew last time is at work by then: the wizard would come over the page and close the menu they opened.
  const [known] = useState(profileWasComplete);
  const [waited, setWaited] = useState(false);
  useEffect(() => {
    if (known) return;
    const timer = setTimeout(() => setWaited(true), FIRST_READ_GRACE_MS);
    return () => clearTimeout(timer);
  }, [known]);
  const complete = profile.data?.complete;
  useEffect(() => {
    if (complete !== undefined) keepProfileComplete(complete);
  }, [complete]);
  useEffect(() => {
    if (!first) return;
    setAuto(true);
    if (progress.step === "you" && !progress.closed && !progress.visited.includes("you")) return;
    const required: Progress = {
      step: "you",
      visited: progress.visited.filter((step) => step !== "you"),
      closed: false,
    };
    saveProgress(required);
    setProgress(required);
  }, [first, progress]);
  // hz gone (the network failed, or a proxy in front of it did) is the splash's to say; the wizard waits behind it.
  const unreachable = profile.isError && unreachableError(profile.error);
  const shown =
    !unreachable &&
    wizardOpen({
      settings: params.has("settings"),
      asked,
      first,
      unknown,
      waited,
      failed: profile.isError,
      temporarilyHidden,
      auto,
      unfinished,
    });
  useEffect(() => publishOnboardingOpen(shown), [shown]);
  useEffect(() => () => publishOnboardingOpen(false), []);
  if (!shown) return null;
  const ready = profile.isSuccess && profile.data.complete;
  const current = ready ? progress : { ...progress, step: "you" as const };
  const update = (next: Progress) => {
    saveProgress(next);
    setProgress(next);
  };
  const close = async (finished = false) => {
    if (unknown) {
      setTemporarilyHidden(true);
      return;
    }
    if (!ready || checking) return;
    setChecking(true);
    const latest = await profile.refetch({ cancelRefetch: false });
    setChecking(false);
    if (!latest.isSuccess || !latest.data.complete) return;
    update({ ...progress, step: finished ? "you" : progress.step, closed: true });
    setAuto(false);
    if (asked)
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          next.delete("onboarding");
          return next;
        },
        { replace: true },
      );
  };
  return (
    <OnboardingWizard
      progress={current}
      profile={profile.data}
      profileError={profile.isError}
      checking={checking}
      ready={ready}
      onRetry={() => {
        void client.cancelQueries({ queryKey: ["org", "show"], exact: true }).then(() => profile.refetch());
      }}
      onProgress={update}
      onClose={(finished) => void close(finished)}
    />
  );
}

type Props = {
  progress: Progress;
  profile: SchemaProfile | undefined;
  profileError: boolean;
  checking: boolean;
  ready: boolean;
  onRetry: () => void;
  onProgress: (progress: Progress) => void;
  onClose: (finished?: boolean) => void;
};

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Whether `element` takes part in Tab order now: not inside something hidden (the step list on a narrow window). */
const shown = (element: HTMLElement) =>
  typeof element.checkVisibility === "function" ? element.checkVisibility() : true;

function OnboardingWizard({ progress, profile, profileError, checking, ready, onRetry, onProgress, onClose }: Props) {
  const titleId = useId();
  const dialog = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const index = STEPS.indexOf(progress.step);
  const last = index === STEPS.length - 1;
  // Each step starts with its heading focused, so a screen reader reads where you are and Tab goes on from there.
  // Before the step is on screen: later it took the focus from a field someone, or a password manager, filled at once.
  // biome-ignore lint/correctness/useExhaustiveDependencies: the step changing is what moves the focus
  useLayoutEffect(() => heading.current?.focus(), [progress.step]);
  // Escape follows the same profile check as the close button; its heading takes the focus above.
  usePaneFocus({ open: true, pane: dialog, onClose: () => onClose(), into: "none" });
  // Next marks a step done; Skip and the step list only move.
  const go = (step: StepId, done = false) =>
    onProgress({
      ...progress,
      closed: false,
      step,
      visited: done ? [...new Set([...progress.visited, progress.step])] : progress.visited,
    });
  const next = () => (last ? onClose(true) : go(STEPS[index + 1] as StepId, true));
  const skip = () => go(STEPS[index + 1] as StepId);
  // Tab stays inside the dialog.
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "Tab" || !dialog.current) return;
    const items = [...dialog.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter(shown);
    const [first, end] = [items[0], items.at(-1)];
    const inside = items.includes(document.activeElement as HTMLElement);
    if (event.shiftKey && (document.activeElement === first || !inside)) {
      event.preventDefault();
      end?.focus();
    } else if (!event.shiftKey && (document.activeElement === end || !inside)) {
      event.preventDefault();
      first?.focus();
    }
  };
  return (
    <div className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 p-4">
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={keys}
        className="flex h-[min(44rem,100%)] w-[min(56rem,100%)] overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-2xl"
      >
        <nav
          aria-label={t("onboarding.steps")}
          className="hidden w-56 shrink-0 border-r border-border bg-sidebar p-3 sm:block"
        >
          <p id={titleId} className="px-2 pt-1 pb-3 text-ui font-medium">
            {t("onboarding.title")}
          </p>
          <ol className="flex flex-col gap-0.5">
            {STEPS.map((step, position) => (
              <li key={step}>
                <button
                  type="button"
                  disabled={!ready || checking}
                  onClick={() => go(step)}
                  aria-current={step === progress.step ? "step" : undefined}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-ui-sm transition-colors hover:bg-accent/70",
                    step === progress.step ? "bg-accent text-foreground" : "text-muted-foreground",
                  )}
                >
                  <span
                    aria-hidden
                    className="flex size-5 shrink-0 items-center justify-center rounded-full border border-border text-xs"
                  >
                    {progress.visited.includes(step) && step !== progress.step ? (
                      <Check className="size-3" />
                    ) : (
                      position + 1
                    )}
                  </span>
                  {t(`onboarding.${step}.title`)}
                  {progress.visited.includes(step) && <span className="sr-only">{t("onboarding.visited")}</span>}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex h-12 shrink-0 items-center border-b border-border pr-2 pl-5">
            <Gnome age="grown" view="bust" className="mr-2" />
            <p className="text-ui-sm text-muted-foreground">
              {t("onboarding.position", { step: index + 1, count: STEPS.length })}
            </p>
            <div data-pane-chrome="" className="ml-auto">
              <PaneAction
                ghost
                icon={X}
                disabled={profile !== undefined && (!ready || checking)}
                onClick={() => onClose()}
                title={t("onboarding.closeHint")}
              >
                {t("onboarding.close")}
              </PaneAction>
            </div>
          </header>
          <section aria-labelledby={`${titleId}-step`} className="min-h-0 flex-1 overflow-y-auto px-6 pt-5 pb-8">
            <h2 id={`${titleId}-step`} ref={heading} tabIndex={-1} className="text-lg font-medium focus:outline-none">
              {t(`onboarding.${progress.step}.title`)}
            </h2>
            <p className="mt-1 mb-5 text-sm text-muted-foreground">{t(`onboarding.${progress.step}.intro`)}</p>
            {progress.step === "you" ? (
              <You profile={profile} loadFailed={profileError} onRetry={onRetry} />
            ) : (
              <OptionalStep id={progress.step} onClose={() => onClose()} />
            )}
            {checking && (
              <p role="status" className="mt-2 text-sm">
                {t("onboarding.checkingProfile")}
              </p>
            )}
          </section>
          <PaneActions align="end" words="all" className="mt-0 shrink-0 px-5 py-3">
            <PaneAction
              key="back"
              icon={ArrowLeft}
              disabled={index === 0 || checking}
              onClick={() => go(STEPS[index - 1] as StepId)}
            >
              {t("onboarding.back")}
            </PaneAction>
            {!last && index > 0 && (
              <PaneAction key="skip" icon={ChevronsRight} disabled={checking} onClick={skip}>
                {t("onboarding.skip")}
              </PaneAction>
            )}
            <PaneAction
              key="next"
              icon={last ? Check : ArrowRight}
              primary
              disabled={!ready || checking}
              onClick={next}
            >
              {last ? t("onboarding.finish") : t("onboarding.next")}
            </PaneAction>
          </PaneActions>
        </div>
      </div>
    </div>
  );
}

function OptionalStep({ id, onClose }: { id: Exclude<StepId, "you">; onClose: () => void }) {
  switch (id) {
    case "team":
      return <Team />;
    case "look":
      return <ThemePreviews />;
    case "ai":
      return (
        <>
          <SettingsLink section="ai" label="onboarding.ai.open" />
          <OnThisMacOffer />
        </>
      );
    case "connectors":
      return <SettingsLink section="connectors" label="onboarding.connectors.open" />;
    case "notifications":
      return <Notifications onClose={onClose} />;
    case "first":
      return <MeetStep />;
  }
}

/** Settings temporarily takes the wizard's place so its current step is still there on return. */
function SettingsLink({ section, label }: { section: string; label: MessageKey }) {
  const [, setParams] = useSearchParams();
  return (
    <Button
      type="button"
      variant="outline"
      className="self-start"
      onClick={() =>
        setParams((current) => {
          const next = new URLSearchParams(current);
          next.set("onboarding", "");
          next.set("settings", section);
          next.delete("q");
          return next;
        })
      }
    >
      {t(label)}
    </Button>
  );
}

function Saved({ state, error }: { state: "idle" | "pending" | "success" | "error"; error?: string }) {
  return (
    <p role="status" className="flex min-h-5 items-center gap-1 text-xs text-muted-foreground">
      {state === "success" && <Gnome state="done" view="bust" className="size-5" />}
      {state === "pending" ? t("onboarding.saving") : state === "success" ? t("onboarding.saved") : (error ?? "")}
    </p>
  );
}

const field = "h-8 w-full rounded-lg border border-border bg-input px-2.5 text-sm";
const selectField = cn(field, "min-w-0 max-w-full pr-8");

function You({
  profile,
  loadFailed,
  onRetry,
}: {
  profile: SchemaProfile | undefined;
  loadFailed: boolean;
  onRetry: () => void;
}) {
  return (
    <div className="flex max-w-md flex-col items-start gap-4">
      {loadFailed ? (
        <>
          <p role="alert" className="text-sm text-bad">
            {t("onboarding.you.loadFailed")}
          </p>
          <Button variant="outline" onClick={onRetry}>
            {t("onboarding.retryProfile")}
          </Button>
        </>
      ) : !profile ? (
        <>
          <p role="status" className="text-sm">
            {t("onboarding.checkingProfile")}
          </p>
          <Button variant="outline" onClick={onRetry}>
            {t("onboarding.retryProfile")}
          </Button>
        </>
      ) : !profile.complete ? (
        <p role="status" className="text-sm">
          {t("onboarding.you.required")}
        </p>
      ) : null}
      {profile && <YouForm me={profile} />}
      {(!profile || loadFailed || profile.complete === false) && (
        <SettingsLink section="you" label="onboarding.you.settings" />
      )}
    </div>
  );
}

function YouForm({ me }: { me: SchemaProfile }) {
  const [name, setName] = useState(me.name ?? "");
  const [handle, setHandle] = useState(me.handle ?? "");
  const saveName = useSetSetting();
  const saveHandle = useSetSetting();
  const saveRole = useSetSetting();
  const saveZone = useSetSetting();
  const ids = { name: useId(), handle: useId(), role: useId(), zone: useId() };
  const browserZone = ownZone();
  return (
    <div className="flex w-full flex-col gap-4">
      <div className="flex flex-col gap-1">
        <label htmlFor={ids.name} className="text-sm">
          {t("onboarding.you.name")}
        </label>
        <input
          id={ids.name}
          className={field}
          value={name}
          placeholder={t("onboarding.you.namePlaceholder")}
          autoComplete="name"
          onChange={(event) => setName(event.target.value)}
          onBlur={(event) => {
            const typed = event.currentTarget.value.trim(); // what stands there: `name` may be one event behind
            if (typed && typed !== me.name) saveName.mutate({ key: "org.name", value: JSON.stringify(typed) });
          }}
        />
        <ProfileSave save={saveName} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={ids.handle} className="text-sm">
          {t("onboarding.you.handle")}
        </label>
        <input
          id={ids.handle}
          className={field}
          value={handle}
          aria-describedby={`${ids.handle}-hint`}
          aria-invalid={saveHandle.isError || undefined}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          onChange={(event) => setHandle(event.target.value)}
          onBlur={(event) => {
            const typed = event.currentTarget.value.trim(); // as for the name
            if (typed && typed !== me.handle) saveHandle.mutate({ key: "org.handle", value: JSON.stringify(typed) });
          }}
          onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
        />
        <p id={`${ids.handle}-hint`} className="text-xs text-muted-foreground">
          {t("onboarding.you.handleHint")}
        </p>
        <ProfileSave save={saveHandle} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={ids.role} className="text-sm">
          {t("onboarding.you.role")}
        </label>
        <select
          id={ids.role}
          className={selectField}
          value={me.role ?? ""}
          onChange={(event) => event.target.value && saveRole.mutate({ key: "org.role", value: event.target.value })}
        >
          <option value="">{t("settings.notSet")}</option>
          {ROLES.map(([role, label]) => (
            <option key={role} value={role}>
              {label}
            </option>
          ))}
        </select>
        {me.retired_role && (
          <output className="block text-xs text-warn">{t("profile.retiredRole", { role: me.retired_role })}</output>
        )}
        <ProfileSave save={saveRole} />
      </div>
      <div className="flex flex-col gap-1">
        <span className="text-sm">{t("onboarding.you.zone")}</span>
        <TimeZonePicker
          id={ids.zone}
          value={me.timezone ?? ""}
          label={t("onboarding.you.zone")}
          onChange={(zone) => saveZone.mutate({ key: "org.timezone", value: zone })}
        />
        {!me.timezone && (
          <Button
            variant="ghost"
            size="sm"
            className="self-start"
            onClick={() => saveZone.mutate({ key: "org.timezone", value: browserZone })}
          >
            {t("onboarding.you.useZone", { zone: browserZone })}
          </Button>
        )}
        <ProfileSave save={saveZone} />
      </div>
    </div>
  );
}

/** Always holds its line: leaving a field saves it, and a line that appeared only then moved the next control away
 * between press and release, so its click (the time zone button's) was lost. */
function ProfileSave({ save }: { save: ReturnType<typeof useSetSetting> }) {
  return save.isError ? (
    <p role="alert" className="min-h-5 text-xs text-bad">
      {save.error.message}
    </p>
  ) : (
    <Saved state={save.status} />
  );
}

/** A command that changes this machine, typed into the terminal only after the person confirms it here. */
function Confirmed({
  command,
  label,
  disabled,
  onRun,
}: {
  command: string;
  label: string;
  disabled?: boolean;
  onRun?: () => void;
}) {
  // The command as it was when asked, so editing the field behind the question can't change what runs.
  const [asking, setAsking] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const done = (run: boolean) => {
    if (run && asking) {
      runCommand(asking);
      onRun?.();
    }
    setSent(run);
    setAsking(null);
    // The question unmounts; the focus goes back to the button that asked it.
    window.setTimeout(() => trigger.current?.focus());
  };
  const question = useRef<HTMLFieldSetElement>(null);
  usePaneFocus({ open: asking !== null, pane: question, onClose: () => done(false) });
  if (asking !== null)
    return (
      <fieldset
        ref={question}
        aria-label={label}
        className="flex flex-col gap-1 rounded-lg border border-border bg-card p-2"
      >
        <p className="text-sm">
          {t("onboarding.confirm")} <code className="font-mono text-xs">{asking}</code>
        </p>
        <PaneActions align="end" words="all">
          <PaneAction key="cancel" icon={X} onClick={() => done(false)}>
            {t("onboarding.cancel")}
          </PaneAction>
          <PaneAction key="run" icon={Play} primary autoFocus onClick={() => done(true)}>
            {t("onboarding.run")}
          </PaneAction>
        </PaneActions>
      </fieldset>
    );
  return (
    <div className="flex items-center gap-2">
      <Button ref={trigger} variant="outline" disabled={disabled} onClick={() => setAsking(command)}>
        {label}
      </Button>
      {sent && (
        <span role="status" className="text-xs text-muted-foreground">
          {t("onboarding.sent")}
        </span>
      )}
    </div>
  );
}

/** `hz system layer list`: the layers installed, to pick your team's. */
const useLayers = () =>
  useQuery({ queryKey: ["system", "layer", "list"], queryFn: () => unwrap(api.GET("/system/layer/list")) });

function Team() {
  const config = useConfig();
  // The repository field starts from the configured one, so it waits for the configuration.
  return config.data ? <TeamForm /> : null;
}

function TeamForm() {
  const saved = useSetting("team", "repository");
  const layer = useSetting("team", "layer");
  const savedName = useSetting("team", "name");
  const [url, setUrl] = useState(saved);
  const [name, setName] = useState(savedName);
  const layers = useLayers();
  const set = useSetSetting();
  const ids = { url: useId(), layer: useId(), name: useId() };
  const chosen = layers.data?.layers.find((entry) => entry.name === layer);
  const valid = /^(https:\/\/|git@)[\w./:@+-]+$/.test(url.trim());
  return (
    <div className="flex max-w-lg flex-col gap-5">
      <div className="flex flex-col gap-1">
        <label htmlFor={ids.name} className="text-sm">
          {t("onboarding.team.name")}
        </label>
        <input
          id={ids.name}
          className={field}
          value={name}
          maxLength={60}
          placeholder="Payments"
          autoComplete="off"
          onChange={(event) => setName(event.target.value)}
          onBlur={(event) => {
            const typed = event.currentTarget.value.trim(); // as for the person's name
            if (typed !== savedName) set.mutate({ key: "team.name", value: typed || null });
          }}
          onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
        />
        <p className="text-xs text-muted-foreground">{t("onboarding.team.nameHint")}</p>
        <Saved state={set.status} error={set.error?.message} />
      </div>
      <TeamShortNameField name={name} />
      <div className="flex flex-col gap-1">
        <label htmlFor={ids.url} className="text-sm">
          {t("onboarding.team.repository")}
        </label>
        <input
          id={ids.url}
          className={field}
          value={url}
          placeholder="https://github.com/acme/payments-team"
          onChange={(event) => setUrl(event.target.value)}
        />
        <p className="text-xs text-muted-foreground">{t("onboarding.team.repositoryHint")}</p>
        <Confirmed command={`hz team join ${url.trim()}`} label={t("onboarding.team.join")} disabled={!valid} />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={ids.layer} className="text-sm">
          {t("onboarding.team.layer")}
        </label>
        <select
          id={ids.layer}
          className={selectField}
          value={layer}
          // A stored layer stays choosable away from even when none is installed.
          disabled={!layers.data?.layers.length && !layer}
          onChange={(event) => set.mutate({ key: "team.layer", value: event.target.value || null })}
        >
          <option value="">
            {layers.data?.layers.length ? t("onboarding.team.noLayer") : t("onboarding.team.none")}
          </option>
          {/* The stored layer, when it is not installed: shown as it is, never as "no layer". */}
          {layer && !chosen && (
            <option value={layer}>{layers.data ? t("onboarding.team.notInstalled", { layer }) : layer}</option>
          )}
          {layers.data?.layers.map((entry) => (
            <option key={entry.name} value={entry.name}>
              {entry.name} · {entry.label}
            </option>
          ))}
        </select>
        <Saved state={set.status} error={set.error?.message} />
      </div>
      {chosen && (
        <div className="rounded-lg border border-border bg-card p-3 text-sm">
          <p className="font-medium">{t("onboarding.team.brings", { layer: chosen.name })}</p>
          <ul className="mt-1 list-disc pl-5 text-muted-foreground">
            {chosen.playbook && <li>{chosen.playbook}</li>}
            {chosen.adapters.map((adapter) => (
              <li key={adapter}>{adapter}</li>
            ))}
          </ul>
        </div>
      )}
      <SettingsLink section="plugins" label="onboarding.team.plugins" />
    </div>
  );
}

function TeamShortNameField({ name }: { name: string }) {
  const { override, suggestion, source } = useTeamShortName(name);
  const [text, setText] = useState(override);
  const save = useSetSetting();
  const id = useId();
  useEffect(() => setText(override), [override]);
  const commit = (typed: string) => {
    const shortName = typed.trim();
    if (shortName === override) return;
    if (!shortName && source !== "user") {
      setText(override);
      return;
    }
    save.mutate({ key: TEAM_SHORT_NAME_KEY, value: shortName ? toToml(shortName) : null });
  };
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-sm">
        {t("onboarding.team.shortName")}
      </label>
      <input
        id={id}
        className={cn(field, "text-base sm:text-sm")}
        value={text}
        placeholder={suggestion}
        aria-describedby={`${id}-hint`}
        autoComplete="off"
        disabled={source === "env" || save.isPending}
        onChange={(event) => setText(event.target.value)}
        onBlur={(event) => commit(event.currentTarget.value)}
        onKeyDown={(event) => event.key === "Enter" && event.currentTarget.blur()}
      />
      <p id={`${id}-hint`} className="text-xs text-muted-foreground">
        {t("onboarding.team.shortNameHint")}
      </p>
      <Saved state={save.status} error={save.error?.message} />
    </div>
  );
}

/** `hz system daemon status`, re-read while the step is open: the terminal install is seen when it finishes. */
const useDaemonStatus = (enabled: boolean) =>
  useQuery({
    queryKey: ["system", "daemon", "status"],
    queryFn: () => unwrap(api.GET("/system/daemon/status")),
    refetchInterval: 3000,
    enabled,
  });

function Notifications({ onClose }: { onClose: () => void }) {
  const state = useDesktopState();
  const local = isLocalServer();
  const daemon = useDaemonStatus(local).data;
  const [busy, setBusy] = useState(false);
  return (
    <div className="flex max-w-lg flex-col gap-5">
      <Item
        title={t(nativeNotices() ? "notify.native.channel" : "onboarding.notifications.browser")}
        hint={t(notificationStateKey(state))}
      >
        <Button
          variant="outline"
          disabled={busy || state === "on" || state === "unsupported" || state === "install" || state === "denied"}
          onClick={() => {
            setBusy(true);
            void setDesktop(true).finally(() => setBusy(false));
          }}
        >
          {state === "on" ? t("onboarding.notifications.on") : t("onboarding.notifications.allow")}
        </Button>
      </Item>
      <Item
        title={t(local ? "onboarding.notifications.native" : "onboarding.notifications.device")}
        hint={t(local ? "onboarding.notifications.nativeHint" : "onboarding.notifications.deviceHint")}
      >
        <NotificationTest label={t("onboarding.notifications.test")} onTerminal={onClose} />
      </Item>
      {local && (
        <Item title={t("onboarding.notifications.daemon")} hint={t("onboarding.notifications.daemonHint")}>
          {daemon?.installed && daemon.loaded ? (
            <span role="status" className="text-sm text-ok">
              {t("onboarding.notifications.installed")}
            </span>
          ) : (
            <>
              <Button variant="outline" onClick={() => requestOperation(DAEMON_INSTALL)}>
                {t("onboarding.notifications.install")}
              </Button>
              <OperationDialog />
              {daemon?.installed && (
                <span role="status" className="text-xs text-warn">
                  {t("onboarding.notifications.notLoaded")}
                </span>
              )}
            </>
          )}
        </Item>
      )}
    </div>
  );
}

function Item({ title, hint, children }: { title: string; hint: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <p className="text-sm font-medium">{title}</p>
      <p className="text-xs text-muted-foreground">{hint}</p>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

/** Step 7: the same "Meet your first Heinzelmännchen" as the chat's first start. */
function MeetStep() {
  const [created, setCreated] = useState(false);
  const heinzels = useHeinzelSessions();
  // A Heinzel that already exists is the first one: the wizard never asks for a second first start.
  if (created || (heinzels.data?.sessions?.length ?? 0) > 0) return <p role="status">{t("meet.created")}</p>;
  return <MeetHeinzel onCreated={() => setCreated(true)} />;
}
