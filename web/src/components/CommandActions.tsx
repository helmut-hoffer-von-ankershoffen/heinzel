// The one place a button may hand an `hz` command to the terminal (U3): never as a side effect of a click that says
// something else, and never for what the app can do itself. A command whose operation the web head has runs in the app
// with a confirmation and its real steps; any other shows a button that says "Run in terminal", pressed by the person.
// Under text somebody else wrote (a model's answer, an invitation's notes) only what is known to only read runs at once.
import { Play } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { appCallFor } from "@/lib/operationCalls";
import { requestOperation } from "@/lib/operationRun";
import { onlyReads, runInTerminal, typeInTerminal } from "@/lib/terminal";

/** Do what the person asked with `command`: the app's own operation when there is one, else the terminal. */
export function runCommand(command: string): void {
  const call = appCallFor(command);
  if (call) requestOperation(call);
  else runInTerminal(command);
}

/**
 * What pressing the button under a command somebody else wrote does: the app's own operation, which asks first; run in
 * the terminal, only for what is known to only read; else put into the terminal, where the person presses Enter.
 */
export function suggestedAction(command: string): "here" | "run" | "put" {
  if (appCallFor(command)) return "here";
  return onlyReads(command) ? "run" : "put";
}

/** Do that for `command`, which a model or another person wrote. */
export function runSuggested(command: string): void {
  if (suggestedAction(command) === "put") typeInTerminal(command);
  else runCommand(command);
}

/** The labeled button beside a command: "Run it here" for an operation the app has, "Run in terminal" otherwise. */
export function RunCommandButton({ command }: Readonly<{ command: string }>) {
  const here = appCallFor(command) !== undefined;
  return (
    <Button
      variant="ghost"
      size="sm"
      className="h-6 px-1.5"
      onClick={() => runCommand(command)}
      aria-label={here ? t("run.hereAria", { command }) : t("run.terminalAria", { command })}
      title={here ? t("run.here") : t("run.label")}
    >
      <Play aria-hidden />
      {!here && <span className="text-xs">{t("run.terminal")}</span>}
    </Button>
  );
}
