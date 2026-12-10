import { useConnectorReport } from "@/api/queries";
import { t } from "@/i18n";
import { ConnectorSignIn } from "./ConnectorSignIn";

const SIGN_IN_COMMAND = /\bhz (?:setup|system connector connect) ([a-z][a-z0-9-]*)\b/;

/** Whether a connector's message reports a missing or expired sign-in, and which connector its command names. */
function expiredSignIn(text: string): { named: string } | null {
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

/** A sign-in button for an expired sign-in, the original text under Details; otherwise the text. Calendar
 * surfaces use it, so the calendar's connector signs in when the message names none hz knows. */
export function SignInProblem({
  problem,
  capability = "calendar",
}: Readonly<{ problem: string; capability?: string | null }>) {
  const connector = useSignInConnector(problem, { capability: capability ?? undefined });
  if (!connector) return <p>{problem}</p>;
  return (
    <div className="space-y-2">
      <ConnectorSignIn name={connector.name} title={connector.title} />
      <details className="text-[13px] text-muted-foreground">
        <summary className="cursor-pointer">{t("calendar.signInDetails")}</summary>
        <p className="mt-1 break-words">{problem}</p>
      </details>
    </div>
  );
}
