// Settings > Notifications > Push to your devices (ADR 0176): notices also pushed to the Heinzel apps on iPhone, iPad
// and Mac, end-to-end encrypted. Shown only while the preview feature `push_notices` is on. The switches are
// `[system.notify] push` and `push_<kind>`; this device registers through the app's own bridge, never the browser.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ApiError, api, type SchemaPushStatus, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useSetSetting } from "@/api/queries";
import { deviceToken, sessionToken } from "@/api/token";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { t } from "@/i18n";
import { appPlace } from "@/place/device";
import {
  answersFromNotifications,
  chosenScopes,
  isNoticeScope,
  setAnswersFromNotifications,
  setSharesFromDevice,
  sharesFromDevice,
} from "./noticeAnswers";

const REGISTER_DEADLINE_MS = 30_000;
const REMOVE_KEY = "hz.push.pendingRemoval";
const STOPPED_KEY = "hz.push.stopped";
export function pendingPushRemoval() {
  try {
    return localStorage.getItem(REMOVE_KEY);
  } catch {
    return null;
  }
}

const KINDS = ["draft", "heinzel", "failed", "doctor", "release", "plugin", "calendar"] as const;
type Kind = (typeof KINDS)[number];

type WidgetScope = "widget.press";
/**
 * What this hz lets the device's own key do for its widgets: press a button of a card. The app asks for a scope only when
 * the page names it, since an hz refuses a registration with one it doesn't know, and the pushes with it.
 */
export const WIDGET_SCOPES: WidgetScope[] = ["widget.press"];

type Registration = {
  device: string;
  name: string;
  platform: "ios" | "macos";
  environment: "production" | "sandbox";
  topic: string;
  token: string;
  public_key: string;
  /** The app's Ed25519 key for this workspace and what it may do (ADR 0181); passed on as the app gives them. */
  action_key?: string;
  action_scopes?: ("notice.reply" | "notice.decide" | "share.send" | "attention" | WidgetScope)[];
};
/** A key-only registration (ADR 0181): the action key for the countdown, no push token, nothing for the relay. */
export type KeyRegistration = Pick<Registration, "device" | "name" | "platform" | "action_key" | "action_scopes">;
type PushBridge = (request: {
  action: "enable" | "disable" | "status" | "key" | "retire" | "candidate" | "automatic";
  unavailable?: string[];
  device?: string;
  paired?: true;
  share?: boolean;
  widgets?: WidgetScope[];
}) => Promise<unknown>;

/** Ask the app what this device registers. A paired browser says so: only then does the app add its action key. */
export const askPush = (bridge: PushBridge, action: "enable" | "status") =>
  bridge(deviceToken() ? { action, paired: true, widgets: WIDGET_SCOPES } : { action });

/** Tell the app whether this hz takes shares, so its Mac Services entry and menu bar drop stay off otherwise. */
export const tellShares = (bridge: PushBridge, share: boolean) => bridge({ action: "status", share });

/**
 * Whether this device's key shall tell hz of the places its person named (ADR 0181): yes where they said that this
 * workspace is their own, and hz gives it only while “Places you name” is on and one is named. Undefined in an app that
 * tells of no places. It asks the person nothing.
 */
export async function wantsPlaces(): Promise<boolean | undefined> {
  const may = appPlace()?.may;
  if (!may) return;
  return may().then(
    (said) => typeof said === "string",
    () => undefined,
  );
}

/** The phone may have its paired iCloud sign-in in this tab alone. An ordinary sign-in link cannot enroll. */
export function pushPairing() {
  const credential = deviceToken() ?? sessionToken();
  return credential?.startsWith("hzd_") ? credential : null;
}

function asPaired(device: string) {
  return {
    onRequest({ request }: { request: Request }) {
      request.headers.set("Authorization", `Bearer ${device}`);
      return request;
    },
  };
}

/** A fresh read with the same pairing that will register. A prior sign-in's device must already be gone. */
export async function automaticPush(bridge: PushBridge, device: string, current: () => boolean) {
  const candidate = await bridge({ action: "candidate", paired: true });
  if (!candidate || typeof candidate !== "object" || !("previous" in candidate) || !Array.isArray(candidate.previous))
    return null;
  const { data: status, response } = await api.GET("/system/notify/push", {
    middleware: [asPaired(device)],
    signal: AbortSignal.timeout(REGISTER_DEADLINE_MS),
    cache: "no-store",
  });
  if (!response.ok || !status) return null;
  if (status.feature !== true || status.on !== true || !Array.isArray(status.devices) || !Array.isArray(status.removed))
    return null;
  const unavailable = [...status.devices, ...status.removed].map(({ device }) => device);
  if (!current() || candidate.previous.some((id) => unavailable.includes(id))) return null;
  return bridge({ action: "automatic", paired: true, widgets: WIDGET_SCOPES, unavailable });
}

/**
 * Register this device with this browser's paired device token whenever it has one, also while this tab was opened
 * with `hz ui`'s link: the registration belongs to that paired device, so unpairing it ends its pushes (ADR 0176), and
 * hz takes an action key only from a paired device (ADR 0181).
 */
export async function registerPush(body: Registration | KeyRegistration, current: () => boolean = () => true) {
  const device = deviceToken() ?? pushPairing();
  const register = (chosen: ReturnType<typeof chosenScopes<typeof body>> & { places?: boolean }) => {
    if (!current()) throw new Error(t("push.registerFailed"));
    return unwrap(
      api.POST("/system/notify/push-register", {
        body: chosen,
        signal: AbortSignal.timeout(REGISTER_DEADLINE_MS),
        ...(device && { middleware: [asPaired(device)] }),
      }),
    );
  };
  const chosen = chosenScopes(body);
  const places = chosen.action_key ? await wantsPlaces() : undefined;
  if (places === undefined) return register(chosen);
  try {
    return await register({ ...chosen, places });
  } catch (error) {
    // An hz that was updated and not yet started anew serves this page, but doesn't know the word.
    if (error instanceof ApiError && error.status === 422) return register(chosen);
    throw error;
  }
}

/** Whether the app answered with what this device registers (and not a problem, or null while it is off). */
export function isRegistration(value: unknown): value is Registration {
  if (!value || typeof value !== "object") return false;
  const fields = value as Record<string, unknown>;
  return ["device", "name", "platform", "environment", "topic", "token", "public_key"].every(
    (key) => typeof fields[key] === "string",
  );
}

/** Whether the app answered a `key` request with an action key to register without a push registration. */
export function isKeyRegistration(value: unknown): value is KeyRegistration {
  if (!value || typeof value !== "object") return false;
  const fields = value as Record<string, unknown>;
  return ["device", "name", "platform", "action_key"].every((key) => typeof fields[key] === "string");
}

const problemOf = (value: unknown) =>
  value && typeof value === "object" && typeof (value as { problem?: unknown }).problem === "string"
    ? (value as { problem: string }).problem
    : "";

/** The app's push bridge, when this page runs in the Heinzel app; undefined in a browser. */
export function nativePush(): PushBridge | undefined {
  if (typeof window === "undefined") return;
  const push = (window as Window & { heinzelDesktop?: { push?: PushBridge } }).heinzelDesktop?.push;
  return typeof push === "function" ? push : undefined;
}

/** Order registrations and removal on this page so a late registration cannot undo turning push off. */
let pushChange: Promise<unknown> = Promise.resolve();
export function changePush<T>(work: () => Promise<T>): Promise<T> {
  const next = pushChange.then(work);
  pushChange = next.catch(() => undefined);
  return next;
}

export function pushDevice(answer: unknown) {
  if (
    answer &&
    typeof answer === "object" &&
    "permissionNeeded" in answer &&
    answer.permissionNeeded === true &&
    "device" in answer &&
    typeof answer.device === "string"
  ) {
    return { device: answer.device, permissionNeeded: true, answers: false, shares: false };
  }
  if (!isRegistration(answer)) return null;
  const answers = Boolean(answer.action_key && answer.action_scopes?.some(isNoticeScope));
  const shares = Boolean(answer.action_key && answer.action_scopes?.includes("share.send"));
  return { device: answer.device, permissionNeeded: false, answers, shares };
}

export const usePushStatus = () =>
  useQuery({ queryKey: keys.system.notify.push, queryFn: () => unwrap(api.GET("/system/notify/push")) });

export function PushSettings() {
  const status = usePushStatus();
  const client = useQueryClient();
  const save = useSetSetting();
  const headingId = useId();
  const switchId = useId();
  const [problem, setProblem] = useState("");
  const [pendingRemoval, setPendingRemoval] = useState(() => nativePush() && pendingPushRemoval());
  const update = (next: SchemaPushStatus) => client.setQueryData(keys.system.notify.push, next);
  const register = useMutation({
    mutationFn: () =>
      changePush(async () => {
        const bridge = nativePush();
        if (!bridge) throw new Error(t("push.useApp"));
        const existing = await askPush(bridge, "status");
        const answer = isRegistration(existing) ? existing : await askPush(bridge, "enable");
        const problem = problemOf(answer);
        if (problem) throw new Error(problem);
        if (!isRegistration(answer)) return;
        const next = await registerPush(answer).catch(() => {
          throw new Error(t("push.registerFailed"));
        });
        if (Array.isArray(next.devices)) {
          update(next);
          if (next.devices.some(({ device }) => device === answer.device)) return;
        }
        throw new Error(t("push.registerFailed"));
      }),
    onMutate: () => setProblem(""),
    onSettled: () => client.invalidateQueries({ queryKey: keys.system.notify.thisDevice }),
  });
  // This device's own id while push is on here (removing it also forgets its key in the app), and whether the app
  // offers to answer from notifications: only with an action key, which it gives a paired page alone.
  const own = useQuery({
    queryKey: keys.system.notify.thisDevice,
    queryFn: async () => {
      const bridge = nativePush();
      return pushDevice(bridge && (await askPush(bridge, "status")));
    },
    enabled: nativePush() !== undefined,
  });
  const forget = useMutation({
    mutationFn: (device: string | null) =>
      changePush(async () => {
        const pending = pendingPushRemoval();
        const target = device ?? pending ?? own.data?.device;
        if (!target) throw new Error(t("push.none"));
        const self = device === null || target === own.data?.device || target === pending;
        if (self) {
          const bridge = nativePush();
          if (!bridge) throw new Error(t("push.useApp"));
          // Keep the address before dropping the key, even if the page closes during either request.
          localStorage.setItem(REMOVE_KEY, target);
          setPendingRemoval(target);
          const current = pushDevice(await askPush(bridge, "status"));
          // A null status may mean a missing APNs token, locked keychain or a completed local removal.
          // Only the app can distinguish them. Old apps support disable for a known matching identity.
          if (current?.device === target || (!current && localStorage.getItem(STOPPED_KEY) !== target)) {
            const answer = await bridge({ action: current ? "disable" : "retire", device: target });
            const problem = problemOf(answer);
            if (problem) throw new Error(problem);
            if (!answer || typeof answer !== "object" || !("device" in answer) || answer.device !== target) {
              throw new Error(t("push.stopFailed"));
            }
            // Keep the app's receipt through a failed server request, including on earlier app versions.
            localStorage.setItem(STOPPED_KEY, target);
          }
        }
        const query = self ? { device: target, own: true } : { device: target };
        const next = await unwrap(
          api.POST("/system/notify/push-unregister", {
            params: { query },
            signal: AbortSignal.timeout(REGISTER_DEADLINE_MS),
          }),
        );
        // A 503 may carry a result. Only the device list can confirm that this removal reached the workspace.
        if (!Array.isArray(next?.devices) || next.devices.some(({ device }) => device === target)) {
          throw new Error(t("push.removalFailed"));
        }
        update(next);
        if (target === pendingPushRemoval()) {
          localStorage.removeItem(STOPPED_KEY);
          localStorage.removeItem(REMOVE_KEY);
          setPendingRemoval(null);
        }
      }),
    onMutate: () => {
      register.reset();
      setProblem("");
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.system.notify.thisDevice }),
    onError: (error) => setProblem(error.message),
  });
  const allow = useMutation({
    mutationFn: (device: string) =>
      changePush(async () => {
        update(await unwrap(api.POST("/system/notify/push-allow", { params: { query: { device } } })));
        window.dispatchEvent(new Event("heinzel-push-refresh"));
      }),
    onMutate: () => {
      register.reset();
      setProblem("");
    },
    onError: (error) => setProblem(error.message),
  });
  const [answers, setAnswers] = useState(answersFromNotifications);
  const answer = useMutation({
    mutationFn: (on: boolean) =>
      changePush(async () => {
        const bridge = nativePush();
        if (!bridge) throw new Error(t("push.useApp"));
        setAnswersFromNotifications(on);
        setAnswers(on);
        const registration = await askPush(bridge, "status");
        if (!isRegistration(registration)) throw new Error(problemOf(registration) || t("push.useApp"));
        return registerPush(registration);
      }),
    onMutate: () => setProblem(""),
    onSuccess: update,
    // hz still holds what it had: show that.
    onError: (error, on) => {
      setAnswersFromNotifications(!on);
      setAnswers(!on);
      setProblem(error.message);
    },
  });
  const [shares, setShares] = useState(sharesFromDevice);
  const share = useMutation({
    mutationFn: (on: boolean) =>
      changePush(async () => {
        const bridge = nativePush();
        if (!bridge) throw new Error(t("push.useApp"));
        setSharesFromDevice(on);
        setShares(on);
        const registration = await askPush(bridge, "status");
        if (!isRegistration(registration)) throw new Error(problemOf(registration) || t("push.useApp"));
        return registerPush(registration);
      }),
    onMutate: () => setProblem(""),
    onSuccess: update,
    onError: (error, on) => {
      setSharesFromDevice(!on);
      setShares(!on);
      setProblem(error.message);
    },
  });
  const data = status.data;
  if (!data?.feature) return null;
  const registered = data.devices.some(({ device }) => device === own.data?.device);
  const removed = data.removed?.some(({ device }) => device === own.data?.device);
  const setupUnfinished = Boolean(own.data && !registered && !removed);
  const registrationProblem = !registered && !removed ? register.error?.message : undefined;
  const toggle = (key: string, on: boolean) =>
    save.mutate(
      { key: `system.notify.${key}`, value: on ? "true" : "false" },
      {
        onSettled: () => {
          void client.invalidateQueries({ queryKey: keys.system.notify.push });
          if (key === "push" && on) window.dispatchEvent(new Event("heinzel-push-refresh"));
        },
      },
    );
  const busy =
    save.isPending || register.isPending || forget.isPending || allow.isPending || answer.isPending || share.isPending;
  return (
    <section aria-labelledby={headingId} className="mt-6 min-w-0">
      <h4 id={headingId} className="mb-1 text-ui-sm text-muted-foreground">
        {t("push.title")}
      </h4>
      <div className="flex items-center gap-6 border-b border-border/70 py-3">
        <div className="min-w-0 flex-1">
          <p id={switchId} className="text-ui">
            {t("push.toggle")}
          </p>
          <p className="mt-0.5 text-sm text-muted-foreground">{t(data.on ? "push.help" : "push.off")}</p>
        </div>
        <Switch labelledBy={switchId} on={data.on} disabled={busy} onToggle={() => toggle("push", !data.on)} />
      </div>
      <h5 className="mt-4 text-ui-sm text-muted-foreground">{t("push.devices")}</h5>
      {data.devices.length === 0 ? (
        <div className="text-sm text-muted-foreground">
          {!setupUnfinished && <p>{t("push.none")}</p>}
          {!setupUnfinished && !removed && !pendingRemoval && data.on && (
            <p className="mt-1">{t(nativePush() ? "push.here" : "push.noneHelp")}</p>
          )}
        </div>
      ) : (
        <ul>
          {data.devices.map((device) => (
            <li
              key={device.device}
              className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border/70 py-2"
            >
              <span className="min-w-0 flex-1 break-words text-ui">
                {device.name}
                {device.linked === false && (
                  <span className="block text-sm text-muted-foreground">{t("push.unlinked")}</span>
                )}
                {device.actions?.some(isNoticeScope) && (
                  <span className="block text-sm text-muted-foreground">{t("push.answers")}</span>
                )}
              </span>
              <span className="text-sm text-muted-foreground">{t(`push.platform.${device.platform}`)}</span>
              <Button
                variant="ghost"
                size="sm"
                data-pane-action
                disabled={busy}
                aria-label={t("push.forget", { name: device.name })}
                onClick={() => forget.mutate(device.device)}
              >
                {t("push.forgetShort")}
              </Button>
            </li>
          ))}
        </ul>
      )}
      {(data.removed?.length ?? 0) > 0 && (
        <>
          <h5 className="mt-4 text-ui-sm text-muted-foreground">{t("push.removed")}</h5>
          <ul>
            {data.removed?.map((device) => (
              <li
                key={device.device}
                className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border/70 py-2"
              >
                <span className="min-w-0 flex-1 break-words text-ui">{device.name}</span>
                <span className="text-sm text-muted-foreground">{t(`push.platform.${device.platform}`)}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  data-pane-action
                  disabled={busy}
                  aria-label={t("push.allow", { name: device.name })}
                  onClick={() => allow.mutate(device.device)}
                >
                  {t("push.allowShort")}
                </Button>
              </li>
            ))}
          </ul>
        </>
      )}
      {pendingRemoval ? (
        <div className="mt-3">
          <p className="text-sm text-muted-foreground">{t("push.removalPending")}</p>
          <Button size="sm" variant="outline" data-pane-action disabled={busy} onClick={() => forget.mutate(null)}>
            {t("push.retryRemoval")}
          </Button>
        </div>
      ) : nativePush() ? (
        !own.isPending &&
        !removed && (
          <div className="mt-3 flex flex-wrap gap-2">
            {(own.data?.permissionNeeded || setupUnfinished) && (
              <p className="w-full text-sm text-muted-foreground">
                {t(own.data?.permissionNeeded ? "push.permissionNeeded" : "push.setupUnfinished")}
              </p>
            )}
            {registered ? (
              <Button size="sm" variant="outline" data-pane-action disabled={busy} onClick={() => forget.mutate(null)}>
                {t("push.unregister")}
              </Button>
            ) : (
              <>
                <Button size="sm" data-pane-action disabled={busy} onClick={() => register.mutate()}>
                  {t(own.data ? "push.retry" : "push.register")}
                </Button>
                {own.data && (
                  <Button
                    size="sm"
                    variant="outline"
                    data-pane-action
                    disabled={busy}
                    onClick={() => forget.mutate(null)}
                  >
                    {t("push.cancel")}
                  </Button>
                )}
              </>
            )}
          </div>
        )
      ) : (
        <p className="mt-2 text-sm text-muted-foreground">{t("push.useApp")}</p>
      )}
      {(problem || registrationProblem || save.error) && (
        <p role="alert" className="mt-1 text-xs text-bad">
          {problem || registrationProblem || save.error?.message}
        </p>
      )}
      {data.on && (
        <ul aria-label={t("push.kinds")} className="mt-4">
          {KINDS.map((kind) => (
            <KindRow
              key={kind}
              kind={kind}
              on={data.kinds[kind] ?? true}
              disabled={busy}
              onToggle={(on) => toggle(`push_${kind}`, on)}
            />
          ))}
        </ul>
      )}
      {data.on && own.data?.answers && (
        <SwitchRow
          label={t("push.answer")}
          help={t("push.answerHelp")}
          on={answers}
          disabled={busy}
          onToggle={(on) => answer.mutate(on)}
        />
      )}
      {data.share && own.data?.shares && (
        <SwitchRow
          label={t("push.share")}
          help={t("push.shareHelp")}
          on={shares}
          disabled={busy}
          onToggle={(on) => share.mutate(on)}
        />
      )}
    </section>
  );
}

function SwitchRow({
  label,
  help,
  on,
  disabled,
  onToggle,
}: {
  label: string;
  help: string;
  on: boolean;
  disabled: boolean;
  onToggle: (on: boolean) => void;
}) {
  const labelId = useId();
  const helpId = useId();
  return (
    <div className="flex items-center gap-6 border-b border-border/70 py-3">
      <div className="min-w-0 flex-1">
        <p id={labelId} className="text-ui">
          {label}
        </p>
        <p id={helpId} className="mt-0.5 text-sm text-muted-foreground">
          {help}
        </p>
      </div>
      <Switch labelledBy={labelId} on={on} disabled={disabled} onToggle={() => onToggle(!on)} />
    </div>
  );
}

function KindRow({
  kind,
  on,
  disabled,
  onToggle,
}: {
  kind: Kind;
  on: boolean;
  disabled: boolean;
  onToggle: (on: boolean) => void;
}) {
  const labelId = useId();
  return (
    <li className="flex items-center gap-6 border-b border-border/70 py-2">
      <p id={labelId} className="min-w-0 flex-1 text-ui">
        {t(`push.kind.${kind}`)}
      </p>
      <Switch labelledBy={labelId} on={on} disabled={disabled} onToggle={() => onToggle(!on)} />
    </li>
  );
}
