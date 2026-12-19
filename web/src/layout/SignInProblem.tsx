import { useConnectorReport } from "@/api/queries";
import { CopyCommand } from "@/components/common";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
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
export function useSignInConnector(
  text: string,
  { connector, capability }: { connector?: string; capability?: string },
) {
  const expired = expiredSignIn(text);
  const report = useConnectorReport(expired !== null);
  if (!expired) return undefined;
  const connectors = report.data?.connectors ?? [];
  const names = [connector, expired.named].filter(Boolean);
  return (
    connectors.find((entry) => entry.sign_in && names.includes(entry.name)) ??
    (capability
      ? connectors.find(
          (entry) => entry.sign_in && entry.capabilities.some((use) => use.capability === capability && use.used),
        )
      : undefined)
  );
}

/** Whether a calendar message reports a missing or expired connector sign-in (the panel folds its consequences in). */
export const isExpiredSignIn = (text: string | null | undefined) => !!text && expiredSignIn(text) !== null;

const titleOf = (name: string) => `${name.charAt(0).toUpperCase()}${name.slice(1)}`;

/**
 * An expired sign-in, said once: on the computer running Heinzel a sign-in button, anywhere else one plain sentence
 * with the command to run there (copyable). The connector's own error text sits once under Details.
 */
export function SignInProblem({
  problem,
  capability = "calendar",
}: Readonly<{ problem: string; capability?: string | null }>) {
  const connector = useSignInConnector(problem, { capability: capability ?? undefined });
  const expired = expiredSignIn(problem);
  if (!expired) return <p>{problem}</p>;
  const local = isLocalServer();
  const title = connector?.title ?? titleOf(expired.named);
  return (
    <div className="space-y-2">
      {connector && local ? (
        <ConnectorSignIn name={connector.name} title={connector.title} />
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
