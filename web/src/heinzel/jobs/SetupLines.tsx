// What stands fixed for each run of a job (ADR 0194): the words hz sets for its commands, and the command it asks first.
// Never folded and with every hidden character, because the person's yes covers it word for word.
import { t } from "@/i18n";
import type { HeinzelJob } from "./types";
import { lines, seen } from "./words";

/** hz's own sign of the run, where it stands in a value: `RUN` in `_job_setup.py`. */
const SIGN = "{run}";
const CODE = "whitespace-pre-wrap rounded-md bg-muted px-2 py-1 font-mono text-xs [overflow-wrap:anywhere]";

const fixedOf = (setup: HeinzelJob["setup"]) => (setup?.fixed ?? []).map(({ name, value }) => `${name}=${seen(value)}`);
const signed = (setup: HeinzelJob["setup"]) => (setup?.fixed ?? []).some(({ value }) => value.includes(SIGN));

/** All of it as one text, to stand beside how it was; empty when nothing is fixed. */
export function setupWords(setup: HeinzelJob["setup"]): string {
  const fixed = fixedOf(setup);
  return [
    ...(fixed.length > 0 ? [`${t("jobs.setup.fixed")}:`, ...fixed] : []),
    ...(signed(setup) ? [t("jobs.setup.run", { sign: SIGN })] : []),
    ...(setup?.ask_first ? [t("jobs.setup.first"), lines(setup.ask_first)] : []),
  ].join("\n");
}

/** The same as lines of a card, or of a Heinzel's page with `name`: there it says how to change it. */
export function SetupLines({ setup, name }: { setup: HeinzelJob["setup"]; name?: string }) {
  const fixed = fixedOf(setup);
  if (fixed.length === 0 && !setup?.ask_first) return null;
  return (
    <section aria-label={t("jobs.other.setup")} className="flex min-w-0 flex-col gap-1">
      {fixed.length > 0 && (
        <>
          <p className="text-xs text-muted-foreground">{t("jobs.setup.fixed")}:</p>
          <code className={CODE}>{fixed.join("\n")}</code>
          {signed(setup) && <p className="text-xs text-muted-foreground">{t("jobs.setup.run", { sign: SIGN })}</p>}
        </>
      )}
      {setup?.ask_first && (
        <>
          <p className="text-xs text-muted-foreground">{t("jobs.setup.first")}</p>
          <code className={CODE}>{lines(setup.ask_first)}</code>
        </>
      )}
      {name && <p className="text-xs text-muted-foreground">{t("jobs.setup.change", { name })}</p>}
    </section>
  );
}
