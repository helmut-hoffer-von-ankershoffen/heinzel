// What a Heinzel is and where it runs, in the words of its page: the AI that answers for it, and its Mac (ADR 0229).
// With every question it hears its model, since when the Mac runs and is awake, how warm it is, and the power; the rest
// of its Mac it only reads when it looks itself up. So these are three rows.
import { type MessageKey, t } from "@/i18n";

type Sheet = Record<string, unknown>;
const isSheet = (value: unknown): value is Sheet =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** What it hears with every question: nothing of it is told "before", for it is always as it is now. */
export const EACH_TIME = new Set(["time", "power", "runs_on", "mac_since", "mac_heat"]);

const SINCE = ["running", "awake"];
const HEAT = ["processor", "graphics", "fan", "heat"];
/** What hz says of a Mac without one: it needs no word before it. */
const NO_FAN = "no fan";
const HAS = ["system", "memory", "disk", "network", "screens", "language", "time_zone"];

/** What it senses, with its Mac as the three rows it is read in. */
export function macApart(now: Sheet): Sheet {
  const { your_mac: mac, ...rest } = now;
  if (!isSheet(mac)) return now;
  const part = (names: string[]) => {
    const said = names.filter((name) => mac[name]).map((name) => [name, mac[name]]);
    return said.length > 0 ? Object.fromEntries(said) : undefined;
  };
  return { ...rest, mac_since: part(SINCE), mac_heat: part(HEAT), mac_has: part(HAS) };
}

/** These rows as one reads them; null for every other one. */
export function macWords(key: string, value: Sheet): string | null {
  if (key === "runs_on") {
    const effort = typeof value.effort === "string" ? t("senses.effort", { effort: value.effort }) : "";
    return [value.model, value.version, effort, value.through].filter(Boolean).join("; ");
  }
  if (!["mac_since", "mac_heat", "mac_has"].includes(key)) return null;
  return Object.entries(value)
    .map(([name, said]) => (said === NO_FAN ? NO_FAN : t(`senses.mac.${name}` as MessageKey, { said: String(said) })))
    .join("; ");
}
