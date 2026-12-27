// What the card of a new Heinzel says before the press about this computer and this account, and only what is true here:
// where a notification appears, and whose AI does the work. Read while the card stands; a fact hz can't tell is left out.
import { useQuery } from "@tanstack/react-query";
import { api, type SchemaPushStatus, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useConfig } from "@/api/queries";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { together } from "./when";

const CLAUDE_CODE = "claude-code";

/** The person's phones and tablets that get a Heinzel's notifications, each kind once: "iPhone", "iPad". */
function devices(push: SchemaPushStatus | undefined): string[] {
  if (!push?.feature || !push.on || !push.kinds.heinzel) return [];
  const names = push.devices.filter(({ platform }) => platform === "ios").map(({ name }) => /ipad/i.test(name));
  return [...new Set(names)].map((tablet) => t(tablet ? "jobs.place.ipad" : "jobs.place.iphone"));
}

/**
 * Where a notification appears, to follow "A notification each time": ", on this Mac and your iPhone". Where the
 * settings hold it back it says that instead of a place; null while hz has not said.
 */
export function useNoticePlace(): string | null {
  const settings = useConfig().data?.settings;
  const platform = useQuery({
    queryKey: keys.system.daemon.status,
    queryFn: () => unwrap(api.GET("/system/daemon/status")),
    retry: false,
  }).data?.platform;
  const push = useQuery({
    queryKey: keys.system.notify.push,
    queryFn: () => unwrap(api.GET("/system/notify/push")),
    retry: false,
  }).data;
  if (!settings) return null;
  const is = (key: string, value: boolean) =>
    settings.some((one) => one.section === "system.notify" && one.key === key && one.value === value);
  if (is("enabled", false) || is("heinzel", false)) return t("jobs.place.off");
  if (is("quiet", true)) return t("jobs.place.quiet");
  const phones = devices(push);
  if (is("native", false))
    return phones.length > 0 ? t("jobs.place.appAnd", { places: together(phones) }) : t("jobs.place.app");
  const here = isLocalServer() ? "here" : "there";
  const computer = t(`jobs.place.${platform === "darwin" ? "mac" : "computer"}.${here}`);
  return t("jobs.place.on", { places: together([computer, ...phones]) });
}

/** The AI hz uses where nothing else is chosen, and who pays for it. */
export const useChosenAi = () =>
  useQuery({ queryKey: keys.ai.models, queryFn: () => unwrap(api.GET("/ai/models")), retry: false }).data;

/** Who gets the text a Heinzel reads: "Claude, its AI", another one by its name, or words that are true of any. */
export function useReader(): string {
  const used = useChosenAi();
  if (!used?.access) return t("data.someAi");
  return t("data.itsAi", { ai: used.access === CLAUDE_CODE ? "Claude" : used.title });
}

/** Whose AI a new Heinzel works with, and what that costs; null when no AI is chosen or hz can't tell. */
export function useUsage(): string | null {
  const used = useChosenAi();
  if (!used?.access) return null;
  if (used.billing === "api") return t("jobs.uses.api", { title: used.title });
  if (used.billing !== "plan") return t("jobs.uses.other", { title: used.title });
  return used.access === CLAUDE_CODE ? t("jobs.uses.plan") : t("jobs.uses.planOf", { title: used.title });
}
