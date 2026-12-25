// `hz system doctor`: every module's checks, each problem with the command that fixes it.
import { RefreshCw } from "lucide-react";
import type { SchemaHealthReport } from "@/api/client";
import { useDoctor } from "@/api/queries";
import { CodeText, CopyCommand, Loaded, Page, StatusBadge } from "@/components/common";
import { ProcessActivity } from "@/components/ProcessActivity";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { ConnectorSignIn } from "@/layout/ConnectorSignIn";
import { useSignInConnector } from "@/layout/SignInProblem";
import { refreshIcon, refreshName } from "@/lib/refreshFeedback";
import { commandsIn } from "@/lib/utils";

const URGENCY = { down: 0, degraded: 1, up: 2 } as const;

/** Every check in one list, what is broken before what needs attention before what is fine. */
function problemsFirst(checks: SchemaHealthReport["checks"]) {
  return Object.entries(checks)
    .flatMap(([module, list]) => list.map((check) => ({ module, check })))
    .sort((a, b) => URGENCY[a.check.status] - URGENCY[b.check.status]);
}

export function Doctor() {
  const doctor = useDoctor();
  return (
    <Page
      title={t("doctor.title")}
      intro={t("doctor.intro")}
      actions={
        <Button
          variant="outline"
          onClick={() => doctor.refetch()}
          disabled={doctor.isFetching}
          aria-busy={doctor.isFetching}
          aria-label={refreshName(t("doctor.rerun"), doctor.isFetching, doctor.isError)}
        >
          <RefreshCw aria-hidden className={refreshIcon(doctor.isFetching, doctor.isError)} />
          {t("doctor.rerun")}
        </Button>
      }
    >
      <Loaded query={doctor}>
        {(report) => (
          <>
            <p className="flex items-center gap-2 text-lg">
              {t("doctor.status")}
              <StatusBadge status={report.status} />
            </p>
            <ProcessActivity />
            {/* A narrow column (a phone, or the chat beside the page) stacks each check, so no column is cut off. */}
            <div className="@container overflow-x-auto rounded-lg border border-border">
              {/* The columns share the frame's width, whatever is in them: a longer name goes on below instead of
                  pushing the last column over the edge. */}
              <table className="w-full table-fixed text-left text-sm @max-3xl:block">
                <caption className="sr-only">{t("doctor.title")}</caption>
                <thead className="bg-muted text-xs text-muted-foreground @max-3xl:sr-only">
                  <tr>
                    <th scope="col" className="w-[21%] p-2">
                      {t("doctor.module")}
                    </th>
                    <th scope="col" className="w-[18.5%] p-2">
                      {t("doctor.check")}
                    </th>
                    <th scope="col" className="w-26 p-2">
                      {t("doctor.statusColumn")}
                    </th>
                    <th scope="col" className="p-2">
                      {t("doctor.detail")}
                    </th>
                    <th scope="col" className="p-2">
                      {t("doctor.fix")}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border @max-3xl:block">
                  {problemsFirst(report.checks).map(({ module, check }) => (
                    <tr
                      key={`${module}/${check.name}`}
                      className="align-top @max-3xl:flex @max-3xl:flex-wrap @max-3xl:items-center @max-3xl:gap-x-2 @max-3xl:p-2"
                    >
                      <td className="p-2 font-mono text-xs wrap-anywhere @max-3xl:order-3 @max-3xl:w-full @max-3xl:p-0 @max-3xl:text-muted-foreground">
                        {module}
                      </td>
                      <td className="p-2 wrap-anywhere @max-3xl:order-1 @max-3xl:min-w-0 @max-3xl:flex-1 @max-3xl:p-0 @max-3xl:font-medium">
                        {check.name}
                      </td>
                      <td className="p-2 @max-3xl:order-2 @max-3xl:p-0">
                        <StatusBadge status={check.status} />
                      </td>
                      <td className="p-2 @max-3xl:min-w-0 wrap-anywhere text-muted-foreground @max-3xl:order-4 @max-3xl:w-full @max-3xl:p-0 @max-3xl:pt-1">
                        <CodeText text={check.detail} />
                      </td>
                      <td className="p-2 @max-3xl:min-w-0 @max-3xl:order-5 @max-3xl:w-full @max-3xl:p-0">
                        {check.status !== "up" && check.fix && (
                          <div className="flex flex-col items-start gap-1 @max-3xl:pt-2">
                            <DoctorSignIn module={module} detail={check.detail} fix={check.fix} />
                            <span className="text-xs wrap-anywhere text-muted-foreground">
                              <CodeText text={check.fix} />
                            </span>
                            {commandsIn(check.fix).map((command) => (
                              <CopyCommand key={command} command={command} />
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Loaded>
    </Page>
  );
}

/** For an expired sign-in hz can run itself, the connector's Sign in above the command that does it (79dm). */
function DoctorSignIn({ module, detail, fix }: Readonly<{ module: string; detail: string; fix: string }>) {
  const connector = useSignInConnector(`${detail} ${fix}`, { connector: module });
  return connector ? <ConnectorSignIn name={connector.name} title={connector.title} /> : null;
}
