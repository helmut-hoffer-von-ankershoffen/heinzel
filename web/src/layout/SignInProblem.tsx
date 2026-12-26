import type { SchemaHealthReport } from "@/api/client";
import { useConnectorReport } from "@/api/queries";
import { CopyCommand } from "@/components/common";
import { t } from "@/i18n";
import { ConnectorSignIn } from "./ConnectorSignIn";

const SIGN_IN_COMMAND = /\bhz (?:setup|system connector connect) ([a-z][a-z0-9-]*)\b/;

/** Whether a connector's message reports a missing or expired sign-in, and which connector its command names. */
export function expiredSignIn(text: string): { named: string } | null {
  const command = SIGN_IN_COMMAND.exec(text);
  if (!command?.[1] || !/sign(ed)?[ -]?in|expired|invalid_grant/i.test(text)) return null;
  return { named: command[1] };
}

/**
 * The connector whose sign-in hz can run for this message, or none. The message only decides whether to look; the
 * server's report decides who can sign in: the connector the caller or the message names, else, for a surface of one
 * capability, the connector serving it (79dm).
 */
export const useSignInConnector = (text: string, about: { connector?: string; capability?: string }) =>
  useSignInLook(text, about).connector;

/** That connector, and whether hz has not answered yet which ones it can sign in. */
function useSignInLook(text: string, { connector, capability }: { connector?: string; capability?: string }) {
  const expired = expiredSignIn(text);
  const report = useConnectorReport(expired !== null);
  if (!expired) return { connector: undefined, looking: false };
  const connectors = report.data?.connectors ?? [];
  const names = [connector, expired.named].filter(Boolean);
  const found =
    connectors.find((entry) => entry.sign_in && names.includes(entry.name)) ??
    (capability
      ? connectors.find(
          (entry) => entry.sign_in && entry.capabilities.some((use) => use.capability === capability && use.used),
        )
      : undefined);
  return { connector: found, looking: report.isLoading };
}

type Check = SchemaHealthReport["checks"][string][number];

/** Whether this finding is a sign-in that ended or was never made, as the check declares it. */
const signedOut = ({ action, login, status }: Check) =>
  action ? action.kind === "sign-in" : status !== "up" && login?.signed_in === false;

/** What to call it while its connector is not known, or never will be: its check is named after a program. */
export const signInTitle = (module: string, check: Check) =>
  signedOut(check) ? titleOf(check.action?.connector ?? module) : undefined;

/** The connector whose sign-in mends this finding, when hz can run it; the check says so itself or by its words. */
export function useSignInForCheck(module: string, check: Check) {
  const { action } = check;
  const ended = signedOut(check);
  const connector = action?.connector ?? module;
  return useSignInConnector(ended ? `Sign in again: hz setup ${connector}` : `${check.detail} ${check.fix}`, {
    connector,
  });
}

/** Whether a calendar message reports a missing or expired connector sign-in (the panel folds its consequences in). */
export const isExpiredSignIn = (text: string | null | undefined) => !!text && expiredSignIn(text) !== null;

const titleOf = (name: string) => `${name.charAt(0).toUpperCase()}${name.slice(1)}`;

/** The button that signs in to the connector `name`, on a card that has already said what is wrong. */
export function SignInFor({ name }: Readonly<{ name: string }>) {
  const found = useConnectorReport(true).data?.connectors.find((entry) => entry.name === name);
  return found?.sign_in ? <ConnectorSignIn name={name} title={found.title} brief /> : null;
}

/**
 * An expired sign-in, said once: one sentence and the button that signs in again, wherever the person sits. A connector
 * whose sign-in hz can't run gets the command to run on the computer hz runs on (copyable). The connector's own error
 * text, with its command, sits once under Details.
 */
export function SignInProblem({
  problem,
  capability = "calendar",
}: Readonly<{ problem: string; capability?: string | null }>) {
  const { connector, looking } = useSignInLook(problem, { capability: capability ?? undefined });
  const expired = expiredSignIn(problem);
  if (!expired) return <p>{problem}</p>;
  const title = connector?.title ?? titleOf(expired.named);
  return (
    <div className="space-y-2">
      {connector ? (
        <>
          <p>{t("calendar.signInAgain", { title })}</p>
          <ConnectorSignIn name={connector.name} title={connector.title} brief />
        </>
      ) : looking ? (
        <p>{t("calendar.signInAgain", { title })}</p>
      ) : (
        <>
          <p>{t("calendar.signInExpired", { title })}</p>
          <CopyCommand command={`hz setup ${expired.named}`} />
        </>
      )}
      <details className="text-[13px] text-muted-foreground">
        <summary className="cursor-pointer">{t("calendar.signInDetails")}</summary>
        <p className="mt-1 break-words">{problem}</p>
      </details>
    </div>
  );
}
