// Settings > Notifications > Push to your devices (ADR 0176): notices also pushed to the Heinzel apps on iPhone, iPad
// and Mac, end-to-end encrypted. Shown only while the preview feature `push_notices` is on. The switches are
// `[system.notify] push` and `push_<kind>`; this device registers through the app's own bridge, never the browser.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { api, type SchemaPushStatus, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useSetSetting } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { Switch } from "@/layout/SettingControls";

const KINDS = ["draft", "heinzel", "failed", "doctor", "release", "plugin", "calendar"] as const;
type Kind = (typeof KINDS)[number];

type Registration = {
  device: string;
  name: string;
  platform: "ios" | "macos";
  environment: "production" | "sandbox";
  topic: string;
  token: string;
  public_key: string;
};
type PushBridge = (request: { action: "enable" | "disable" }) => Promise<Registration | { problem: string }>;

/** The app's push bridge, when this page runs in the Heinzel app; undefined in a browser. */
export function nativePush(): PushBridge | undefined {
  if (typeof window === "undefined") return;
  const push = (window as Window & { heinzelDesktop?: { push?: PushBridge } }).heinzelDesktop?.push;
  return typeof push === "function" ? push : undefined;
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
  const update = (next: SchemaPushStatus) => client.setQueryData(keys.system.notify.push, next);
  const register = useMutation({
    mutationFn: async () => {
      const bridge = nativePush();
      if (!bridge) throw new Error(t("push.useApp"));
      const answer = await bridge({ action: "enable" });
      if ("problem" in answer) throw new Error(answer.problem);
      return unwrap(api.POST("/system/notify/push-register", { params: { query: answer } }));
    },
    onMutate: () => setProblem(""),
    onSuccess: update,
    onError: (error) => setProblem(error.message),
  });
  const forget = useMutation({
    mutationFn: (device: string) =>
      unwrap(api.POST("/system/notify/push-unregister", { params: { query: { device } } })),
    onSuccess: update,
    onError: (error) => setProblem(error.message),
  });
  const data = status.data;
  if (!data?.feature) return null;
  const toggle = (key: string, on: boolean) =>
    save.mutate(
      { key: `system.notify.${key}`, value: on ? "true" : "false" },
      { onSettled: () => client.invalidateQueries({ queryKey: keys.system.notify.push }) },
    );
  const busy = save.isPending || register.isPending || forget.isPending;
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
          <p className="mt-0.5 text-sm text-muted-foreground">{t("push.help")}</p>
        </div>
        <Switch labelledBy={switchId} on={data.on} disabled={busy} onToggle={() => toggle("push", !data.on)} />
      </div>
      {data.on && (
        <ul aria-label={t("push.kinds")}>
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
      <h5 className="mt-4 text-ui-sm text-muted-foreground">{t("push.devices")}</h5>
      {data.devices.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t("push.none")}</p>
      ) : (
        <ul>
          {data.devices.map((device) => (
            <li
              key={device.device}
              className="flex flex-wrap items-center gap-x-4 gap-y-1 border-b border-border/70 py-2"
            >
              <span className="min-w-0 flex-1 break-words text-ui">{device.name}</span>
              <span className="text-sm text-muted-foreground">{t(`push.platform.${device.platform}`)}</span>
              <Button
                variant="ghost"
                size="sm"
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
      {nativePush() ? (
        <Button className="mt-3" size="sm" disabled={busy} onClick={() => register.mutate()}>
          {t("push.register")}
        </Button>
      ) : (
        <p className="mt-2 text-sm text-muted-foreground">{t("push.useApp")}</p>
      )}
      {(problem || save.error) && (
        <p role="alert" className="mt-1 text-xs text-bad">
          {problem || save.error?.message}
        </p>
      )}
    </section>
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
