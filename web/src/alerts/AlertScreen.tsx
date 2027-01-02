// The alert screen (ADR 0245): like the one at a meeting's end, with the Heinzel, what is the matter, and three
// answers. It comes only when the person asked for it. One screen holds everything that is up.
//
// It must catch no press that was meant for something else. So it opens with no button chosen, it and what lies under it
// after it closes take no press for 700 ms, and it waits while a card asks for a yes or another dialog is open. Text of
// somebody else stands in quotes under their name, as plain text.
import { AlarmClock, ArrowRight, BellOff, Check } from "lucide-react";
import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate } from "react-router";
import { api } from "@/api/client";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Button } from "@/components/ui/button";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { appearanceLook } from "@/heinzel/look";
import { useNow } from "@/heinzel/news";
import { t } from "@/i18n";
import { viewportBounds } from "@/lib/viewport";
import { AlertMarkup } from "./AlertMarkup";
import {
  type AlertView,
  type Answer,
  type SnoozeMinutes,
  useAlerts,
  useAnswerAlerts,
  useEndAlertRight,
} from "./queries";

/** So long no press counts: one that was on its way when the screen came or went was meant for something else. */
export const SHIELD_MS = 700;
const LOOK_MS = 500;

/** Whether something waits for the person's yes, or another dialog is open: the alert comes after it. */
export function asksSomething(): boolean {
  if (document.querySelector(':is(dialog[open], [aria-modal="true"]):not([data-alerts])')) return true;
  const view = viewportBounds();
  return [...document.querySelectorAll<HTMLElement>("[data-asks-you]")].some((card) => {
    const box = card.getBoundingClientRect();
    const hidden = card.checkVisibility && !card.checkVisibility();
    const [right, bottom] = [view.left + view.width, view.top + view.height];
    return !hidden && box.bottom >= view.top && box.top <= bottom && box.right >= view.left && box.left <= right;
  });
}

/** Whether the screen may stand now: it waits for a card, but one that is up is not taken away by a card. */
function useMayStand(wanted: boolean): boolean {
  const [stands, setStands] = useState(false);
  useEffect(() => {
    if (!wanted) return setStands(false);
    if (stands) return;
    const look = () => {
      if (document.visibilityState === "visible" && !asksSomething()) setStands(true);
    };
    look();
    const timer = setInterval(look, LOOK_MS);
    return () => clearInterval(timer);
  }, [wanted, stands]);
  return wanted && stands;
}

/** "Open" pressed in the Mac app's window over other apps: the app has answered it, the page goes there. */
function useOpenFromApp() {
  const navigate = useNavigate();
  useEffect(() => {
    const open = (event: Event) => {
      const route = (event as CustomEvent<{ route?: unknown } | null>).detail?.route;
      if (typeof route === "string" && /^\/(?![/\\])/.test(route)) navigate(route);
    };
    window.addEventListener("hz:alert-open", open);
    return () => window.removeEventListener("hz:alert-open", open);
  }, [navigate]);
}

/** The Mac app shows the alerts in its own window over all apps; an app from before has none and keeps this screen. */
const appShowsThem = () =>
  (window as Window & { heinzelDesktop?: { alertWindow?: boolean } }).heinzelDesktop?.alertWindow === true;

const NONE: AlertView[] = [];

export function AlertScreen() {
  useOpenFromApp();
  return appShowsThem() ? null : <PageScreen />;
}

function PageScreen() {
  const alerts = useAlerts().data;
  const up = alerts?.up ?? NONE;
  const stands = useMayStand(up.length > 0);
  const [closing, setClosing] = useState(false);
  const was = useRef(false);
  // Put the shield and its keyboard handler in place before the next paint or key press.
  useLayoutEffect(() => {
    if (was.current && !stands) setClosing(true);
    was.current = stands;
  }, [stands]);
  useEffect(() => {
    if (!closing) return;
    const timer = setTimeout(() => setClosing(false), SHIELD_MS);
    return () => clearTimeout(timer);
  }, [closing]);
  if (stands) return <Screen up={up} veiled={alerts?.hide_titles === true} />;
  return closing ? <Shield /> : null;
}

/** What catches the presses right after the screen closed, also those of the keyboard. */
function Shield() {
  useLayoutEffect(() => {
    const swallow = (event: KeyboardEvent) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      event.stopPropagation();
    };
    window.addEventListener("keydown", swallow, true);
    return () => window.removeEventListener("keydown", swallow, true);
  }, []);
  return createPortal(
    <div aria-hidden="true" data-testid="alert-shield" className="fixed inset-0 z-(--layer-modal)" />,
    document.body,
  );
}

function Screen({ up, veiled }: { up: AlertView[]; veiled: boolean }) {
  const navigate = useNavigate();
  const answer = useAnswerAlerts();
  const title = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const opened = useRef(false);
  const [ready, setReady] = useState(false);
  useLayoutEffect(() => {
    const element = dialog.current;
    const before = document.activeElement as HTMLElement | null;
    if (!element) return;
    if (!element.open) element.showModal();
    element.focus(); // the screen itself, so that Enter and Space press nothing
    return () => {
      if (element.open) element.close();
      // After Open the keyboard stays with the page that opens, never on a button there.
      if (!opened.current && before?.isConnected) before.focus();
    };
  }, []);
  // Something new on the screen moves the buttons: then they rest again.
  const shape = String(veiled) + up.map((each) => `${each.alert_id} ${each.at} ${each.before.length}`).join();
  useLayoutEffect(() => {
    void shape;
    setReady(false);
    const timer = setTimeout(() => setReady(true), SHIELD_MS);
    return () => clearTimeout(timer);
  }, [shape]);
  // Seen here, so neither the Mac nor a phone says it again.
  const notices = up
    .map((each) => each.notice)
    .filter(Boolean)
    .join();
  useEffect(() => {
    // With hz away it is said once more there, which is all that is lost.
    if (notices) api.POST("/system/notify/ack", { params: { query: { ids: notices } } }).catch(() => undefined);
  }, [notices]);
  const ids = (which: AlertView[]) => which.map((each) => each.alert_id);
  // The browser closes a dialog on the second Escape whatever the page says. Then it has to be the top one again, or the
  // keyboard is back on what lies under it.
  const again = () => {
    const element = dialog.current;
    if (!element || element.open) return;
    element.showModal();
    element.focus();
  };
  const snooze = (alert: AlertView, minutes: SnoozeMinutes) => {
    if (ready && !veiled && !answer.isPending) answer.mutate({ alert_ids: [alert.alert_id], answer: "later", minutes });
  };
  const say = (said: Answer) => {
    if (ready && !answer.isPending) answer.mutate({ alert_ids: ids(up), answer: said });
  };
  const open = async (alert: AlertView) => {
    if (!ready || answer.isPending) return;
    opened.current = true;
    // The others would cover what opens: they are back in ten minutes.
    const others = ids(up.filter((each) => each !== alert));
    try {
      await answer.mutateAsync({
        alert_ids: [alert.alert_id],
        answer: "open",
        ...(others.length ? { also_later: others } : {}),
      });
      navigate(alert.route);
    } catch {
      opened.current = false;
    }
  };
  const [first] = up;
  const { name, look } = useNow(first?.session_id, { name: first?.name, look: first?.appearance });
  if (!first) return null;
  const alone = up.length === 1;
  const chooseSnooze = alone && !veiled && first.screen?.choose_snooze;
  const timer = alone && !veiled && first.key.startsWith("timer:");
  const rich = alone && !veiled && !!(first.screen?.html || first.counts);
  return createPortal(
    <dialog
      ref={dialog}
      data-alerts=""
      role="alertdialog"
      aria-modal="true"
      aria-labelledby={title}
      tabIndex={-1}
      className="viewport-overlay fixed z-(--layer-modal) m-0 flex max-h-none max-w-none items-center justify-center border-0 bg-transparent p-4 text-foreground outline-none backdrop:bg-black/50"
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault(); // so the browser has no reason to close it
        if (!event.repeat) say("later");
      }}
      onCancel={(event) => {
        event.preventDefault();
        say("later");
      }}
      onClose={again}
    >
      <div
        data-ready={ready}
        data-report={rich}
        className="flex max-h-full w-[min(25rem,100%)] flex-col gap-4 rounded-2xl border-2 border-warn bg-popover p-5 shadow-2xl data-[report=true]:gap-1 data-[report=true]:p-3 sm:data-[report=true]:w-[min(40rem,100%)]"
      >
        <div
          className={
            rich
              ? "flex shrink-0 items-center justify-center gap-2 text-center"
              : "flex flex-col items-center gap-2 text-center"
          }
        >
          <HeinzelAvatar
            {...appearanceLook(look)}
            className={rich ? "h-8 w-auto shrink-0" : alone ? "h-36 w-auto shrink-0" : "h-20 w-auto shrink-0"}
          />
          <h2 id={title} className="text-ui font-medium">
            {alone
              ? t("alerts.label", { name: name ?? first.name })
              : t("alerts.several", { count: String(up.length) })}
          </h2>
        </div>
        <ul className="-mx-1 flex min-h-0 flex-col divide-y divide-border overflow-y-auto px-1">
          {!veiled &&
            up.map((alert) => (
              <Row
                key={alert.alert_id}
                alert={alert}
                alone={alone}
                ready={ready && !answer.isPending}
                onSnooze={(minutes) => snooze(alert, minutes)}
                onCount={(counter, button) => {
                  if (ready && !veiled && !answer.isPending && alert.counts) {
                    answer.mutate({ alert_id: alert.alert_id, counter, button, version: alert.counts.version });
                  }
                }}
                onOpen={() => open(alert)}
              />
            ))}
        </ul>
        <div className="flex flex-wrap items-center justify-center gap-2">
          {chooseSnooze ? (
            <Snooze
              key={first.alert_id}
              ready={ready && !answer.isPending}
              onSnooze={(minutes) => snooze(first, minutes)}
            />
          ) : (
            <Button
              type="button"
              className="min-h-11"
              aria-disabled={!ready}
              title={t("alerts.laterHelp")}
              onClick={() => say("later")}
            >
              <AlarmClock aria-hidden />
              {timer ? t("alerts.snooze") : t("alerts.later")}
            </Button>
          )}
          <Button
            type="button"
            variant={timer ? "solid" : undefined}
            className="min-h-11"
            aria-disabled={!ready}
            onClick={() => say("got-it")}
          >
            <Check aria-hidden />
            {t("alerts.gotIt")}
          </Button>
          {alone && (veiled || first.screen?.show_open !== false) && (
            <Button
              type="button"
              variant={timer ? undefined : "solid"}
              className="min-h-11"
              aria-disabled={!ready}
              onClick={() => open(first)}
            >
              <ArrowRight aria-hidden />
              {t("alerts.open")}
            </Button>
          )}
        </div>
      </div>
    </dialog>,
    document.body,
  );
}

function Snooze({ ready, onSnooze }: { ready: boolean; onSnooze: (minutes: SnoozeMinutes) => void }) {
  const [minutes, setMinutes] = useState<SnoozeMinutes>(10);
  return (
    <div className="flex items-center justify-center gap-2">
      <select
        aria-label={t("alerts.snoozeDuration")}
        className="min-h-11 rounded-md border border-border bg-popover px-2 text-sm"
        disabled={!ready}
        value={minutes}
        onChange={(event) => setMinutes(Number(event.target.value) as SnoozeMinutes)}
      >
        {[5, 10, 15, 30].map((value) => (
          <option key={value} value={value}>
            {t("alerts.minutes", { count: String(value) })}
          </option>
        ))}
      </select>
      <Button type="button" className="min-h-11" aria-disabled={!ready} onClick={() => ready && onSnooze(minutes)}>
        <AlarmClock aria-hidden />
        {t("alerts.snoozeChoice")}
      </Button>
    </div>
  );
}

/** What several people wrote in one topic: each in quotes under its writer's name. */
function Pieces({ alert, writer }: { alert: AlertView; writer: string }) {
  const pieces = [{ writer, line: alert.line, at: alert.at }, ...alert.before];
  return (
    <ul className="flex flex-col gap-1 text-left text-sm">
      {pieces.map((piece) => (
        <li key={`${piece.at} ${piece.writer} ${piece.line}`}>
          <span className="text-muted-foreground">{t("alerts.piece", { name: seen(piece.writer) })}</span>{" "}
          <q className="[quotes:none]">“{seen(piece.line)}”</q>
        </li>
      ))}
      {alert.more > 0 && (
        <li className="text-xs text-muted-foreground">{t("alerts.more", { count: String(alert.more) })}</li>
      )}
    </ul>
  );
}

type CounterPress = (counter: number, button: number) => void;

function Counters({ alert, ready, onCount }: { alert: AlertView; ready: boolean; onCount: CounterPress }) {
  return alert.screen?.counters?.map((counter, index) => (
    <fieldset key={counter.label} className="my-1 min-w-0 max-w-full rounded-xl border border-border p-2">
      <legend className="px-2 text-sm [overflow-wrap:anywhere]">
        {seen(counter.label)}{" "}
        <output className="ms-1 text-lg font-semibold tabular-nums">{alert.counts?.values[index]}</output>
      </legend>
      <div className="flex flex-wrap justify-center gap-2">
        {counter.buttons.map((action, button) => (
          <Button
            key={action.label}
            type="button"
            variant="outline"
            className="h-auto min-h-11 max-w-full whitespace-normal [overflow-wrap:anywhere]"
            aria-disabled={!ready}
            onClick={() => ready && onCount(index, button)}
          >
            {seen(action.label)}{" "}
            <span className="shrink-0 tabular-nums">
              {action.mode === "set" ? "=" : action.by >= 0 ? "+" : ""}
              {action.by}
            </span>
          </Button>
        ))}
      </div>
    </fieldset>
  ));
}

function Row({
  alert,
  alone,
  ready,
  onOpen,
  onCount,
  onSnooze,
}: {
  alert: AlertView;
  alone: boolean;
  ready: boolean;
  onOpen: () => void;
  onCount: CounterPress;
  onSnooze: (minutes: SnoozeMinutes) => void;
}) {
  const end = useEndAlertRight(alert.session_id);
  const line = seen(alert.line);
  return (
    <li
      data-report={alone && !!alert.screen?.html && !!alert.counts}
      className={
        alone
          ? "flex flex-col items-center gap-1 text-center sm:data-[report=true]:grid sm:data-[report=true]:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] sm:data-[report=true]:gap-x-4"
          : "flex flex-col gap-1 py-3"
      }
    >
      <div className={alone ? "contents" : "flex items-start gap-3"}>
        <div className="w-full min-w-0 flex-1 [overflow-wrap:anywhere]">
          <p className={alone ? "text-xl font-semibold" : "font-semibold"}>{seen(alert.title)}</p>
          {alert.writer !== null && alert.before.length > 0 && <Pieces alert={alert} writer={alert.writer} />}
          {line && alert.writer !== null && !alert.before.length && (
            <figure className="text-sm">
              <figcaption className="text-xs text-muted-foreground">
                {t("alerts.writes", { name: seen(alert.writer) })}
              </figcaption>
              <blockquote>“{line}”</blockquote>
            </figure>
          )}
          {line && alert.writer === null && <p className="text-sm">{line}</p>}
          {alert.screen?.detail && <p className="text-sm">{seen(alert.screen.detail)}</p>}
          {alert.screen?.html && <AlertMarkup html={alert.screen.html} title={seen(alert.title)} />}
          <p className="text-xs text-muted-foreground">
            {alone ? momentWords(alert.at, undefined) : `${alert.name}, ${momentWords(alert.at, undefined)}`}
          </p>
        </div>
        {!alone && alert.screen?.show_open !== false && (
          <Button
            type="button"
            className="min-h-11 shrink-0"
            aria-disabled={!ready}
            aria-label={t("alerts.openLabel", { title: seen(alert.title) })}
            onClick={onOpen}
          >
            {t("alerts.open")}
          </Button>
        )}
      </div>
      {alert.counts && (
        <div className="min-w-0 max-w-full">
          <Counters alert={alert} ready={ready} onCount={onCount} />
        </div>
      )}
      {!alone && alert.screen?.choose_snooze && <Snooze ready={ready} onSnooze={onSnooze} />}
      {!alert.key.startsWith("timer:") && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="min-h-11 self-start text-muted-foreground data-[alone=true]:self-center"
          data-alone={alone}
          aria-disabled={!ready || end.isPending}
          aria-label={t("alerts.stopLabel", { what: seen(alert.what) })}
          onClick={() => ready && !end.isPending && end.mutate(alert.right_id)}
        >
          <BellOff aria-hidden />
          {t("alerts.stop")}
        </Button>
      )}
    </li>
  );
}
