// Settings > Browser: native browser preferences and sign-in help.
import { useEffect, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { ChromeCookies } from "./ChromeCookies";
import { linkModeAvailable, readLinkMode, writeLinkMode } from "./linkMode";

type AgentSwitch = { browserAgents?: (on?: boolean) => Promise<boolean> };
type BrowserSettingsBridge = {
  browser?: (request: Record<string, unknown>) => Promise<{ notice?: string | null }>;
  clientFlavor?: string;
  clientOS?: string;
};

/** Whether agents may use the Mac app's browser. The app keeps the choice; an app without the switch shows none. */
function AgentsInBrowser() {
  const id = useId();
  const agents = (window as Window & { heinzelDesktop?: AgentSwitch }).heinzelDesktop?.browserAgents;
  const [on, setOn] = useState<boolean | null>(null);
  useEffect(() => {
    void agents?.().then(setOn, () => {});
  }, [agents]);
  if (!agents) return null;
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="flex items-center gap-2 text-sm">
        <input
          id={id}
          type="checkbox"
          role="switch"
          aria-checked={on === true}
          checked={on === true}
          disabled={on === null}
          onChange={(event) => void agents(event.target.checked).then(setOn, () => {})}
        />
        {t("settings.browserAgents")}
      </label>
      <p className="text-xs text-muted-foreground">{t("settings.browserAgentsHelp")}</p>
    </div>
  );
}

export function BrowserSettings() {
  const id = useId();
  const available = linkModeAvailable();
  const [on, setOn] = useState<boolean | null>(null);
  const app = (window as Window & { heinzelDesktop?: BrowserSettingsBridge }).heinzelDesktop;
  const browser = app?.browser;
  const apple = app?.clientFlavor === "native";
  const appleMobile = apple && (app.clientOS === "iOS" || app.clientOS === "iPadOS");
  const [clearing, setClearing] = useState(false);
  const [clearStatus, setClearStatus] = useState<"done" | "failed" | null>(null);
  const clear = async () => {
    if (!browser || clearing) return;
    setClearing(true);
    setClearStatus(null);
    try {
      const result = await browser({ action: "clear" });
      setClearStatus(result.notice === "clear-failed" ? "failed" : "done");
    } catch {
      setClearStatus("failed");
    } finally {
      setClearing(false);
    }
  };
  useEffect(() => {
    if (available) void readLinkMode().then(setOn, () => setOn(true));
  }, [available]);
  return (
    <div className="flex flex-col gap-3">
      <div>
        <h2 className="text-lg font-medium">{t("settings.browserTitle")}</h2>
        <p className="mt-1 text-ui-sm text-muted-foreground">{t("settings.scope.device")}</p>
      </div>
      {available ? (
        <div className="flex flex-col gap-1">
          <label htmlFor={id} className="flex items-center gap-2 text-sm">
            <input
              id={id}
              type="checkbox"
              role="switch"
              aria-checked={on === true}
              checked={on === true}
              disabled={on === null}
              onChange={(event) => void writeLinkMode(event.target.checked).then(setOn, () => {})}
            />
            {t("settings.linksInBrowser")}
          </label>
          <p className="text-xs text-muted-foreground">{t("settings.linksInBrowserHelp")}</p>
        </div>
      ) : null}
      <AgentsInBrowser />
      {!available && !browser && <p className="text-sm text-muted-foreground">{t("settings.browserWebOnly")}</p>}
      {browser && (
        <div className="flex flex-col items-start gap-2 text-sm">
          <p className="text-muted-foreground">{t("browser.private")}</p>
          <p className="text-muted-foreground">{t("browser.automationNote")}</p>
          <details>
            <summary className="min-h-11 cursor-pointer py-2 font-medium">{t("browser.signInHelp")}</summary>
            <div className="flex flex-col gap-2 text-muted-foreground">
              {appleMobile && <p>{t("browser.signInAutoFill")}</p>}
              <p>{t("browser.signInFallback")}</p>
            </div>
          </details>
          <p className="text-muted-foreground">{t(apple ? "browser.clearDataAppleHint" : "browser.clearDataHint")}</p>
          <Button type="button" variant="outline" disabled={clearing} onClick={() => void clear()}>
            {t("browser.clearData")}
          </Button>
          {clearStatus === "failed" && <p role="alert">{t("browser.clearFailedNote")}</p>}
          {clearStatus === "done" && <output>{t("browser.clearDone")}</output>}
        </div>
      )}
      <ChromeCookies />
    </div>
  );
}
