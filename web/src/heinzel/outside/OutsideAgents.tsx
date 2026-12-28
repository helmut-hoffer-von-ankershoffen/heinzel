// Settings, MCP: the outside agents that give the Heinzels tasks (ADR 0247), when each was here last, what it may hear of,
// and one press that takes its access away.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useSetSetting } from "@/api/queries";
import type { components } from "@/api/schema";
import { Loaded } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import type { Full } from "@/heinzel/jobs/types";
import { together } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { format, t } from "@/i18n";
import { CopyButton } from "@/layout/CopyButton";

type Agents = Full<components["schemas"]["OutsideAgentList"]>;
type Agent = Agents["agents"][number];

const useOutsideAgents = () =>
  useQuery({
    queryKey: keys.heinzel.outsideAgents,
    queryFn: async () => (await unwrap(api.GET("/heinzel/outside-agents"))) as Agents,
    refetchInterval: 20_000,
    retry: false,
  });

function useSwitchAgent() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ agent, away }: Agent) =>
      (await unwrap(
        away
          ? api.POST("/heinzel/let-agent-in", { body: { agent } })
          : api.POST("/heinzel/take-away-agent", { body: { agent } }),
      )) as Agents,
    onSuccess: (agents) => client.setQueryData(keys.heinzel.outsideAgents, agents),
  });
}

function Row({ each }: { each: Agent }) {
  const change = useSwitchAgent();
  const agent = seen(each.name);
  return (
    <li className="flex items-center justify-between gap-3 py-2">
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <p>
          {agent} <span className="text-muted-foreground">({each.company ?? t("outside.unknown")})</span>
        </p>
        <p className="text-muted-foreground">
          {each.last_used ? t("outside.lastUsed", { when: format.dateTime(each.last_used) }) : t("outside.neverUsed")}
          {" · "}
          {t("outside.tasks", { count: each.tasks })}
        </p>
        {each.away && <p>{t("outside.away")}</p>}
        {each.hears.length > 0 && (
          <p className="text-muted-foreground">
            {t("outside.hears", { kinds: together(each.hears.map((kind) => t(`jobs.may.kind.${kind}`))) })}
          </p>
        )}
        {change.error && <p role="alert">{change.error.message}</p>}
      </div>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="shrink-0"
        aria-label={t(each.away ? "outside.letInOf" : "outside.takeAwayOf", { agent })}
        disabled={change.isPending}
        onClick={() => change.mutate(each)}
      >
        {t(each.away ? "outside.letIn" : "outside.takeAway")}
      </Button>
    </li>
  );
}

const HERE = "heinzel.outside_agents";
const OVER_HTTP = "heinzel.outside_agents_over_http";

/** What a coding tool is told once, so that it finds the Heinzels of this Mac. */
export const CREW_LINE = 'claude mcp add --scope user heinzels -- hz system serve mcp --crew --as "Claude Code"';

/** The same from another Mac over ssh, where a command finds no `hz` by its name alone. */
export const CREW_LINE_FAR = `claude mcp add --scope user heinzels-far -- ssh -o BatchMode=yes MAC '~/.local/bin/hz system serve mcp --crew --as "Claude on my other Mac"'`;

function Command({ line, about }: { line: string; about: string }) {
  return (
    <>
      <p className="text-muted-foreground">{about}</p>
      <div className="flex items-center gap-2">
        <code className="min-w-0 flex-1 break-all">{line}</code>
        <CopyButton text={line} label={t("mcp.copyCommand")} />
      </div>
    </>
  );
}

/** One of the two switches; the list is asked again, for the server says what holds. */
function Let({ setting, on, label }: { setting: string; on: boolean; label: string }) {
  const client = useQueryClient();
  const id = useId();
  const save = useSetSetting();
  return (
    <>
      <div className="flex items-center justify-between gap-4">
        <span id={id}>{label}</span>
        <Switch
          labelledBy={id}
          on={on}
          disabled={save.isPending}
          onToggle={() =>
            save.mutate(
              { key: setting, value: on ? "false" : "true" },
              { onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.outsideAgents }) },
            )
          }
        />
      </div>
      {save.error && <p role="alert">{save.error.message}</p>}
    </>
  );
}

export function OutsideAgents() {
  const title = useId();
  const query = useOutsideAgents();
  return (
    <section aria-labelledby={title} className="space-y-2">
      <h4 id={title} className="font-medium">
        {t("outside.title")}
      </h4>
      <p className="text-muted-foreground">{t("outside.about")}</p>
      {query.isError ? (
        <p role="alert">{t("outside.unavailable")}</p>
      ) : (
        <Loaded query={query}>
          {({ on, tokens, agents }) => (
            <>
              <Let setting={HERE} on={on} label={t("outside.here")} />
              {on && (
                <>
                  <Let setting={OVER_HTTP} on={tokens} label={t("outside.overHttp")} />
                  <Command line={CREW_LINE} about={t("outside.connect")} />
                  <Command line={CREW_LINE_FAR} about={t("outside.connectFar")} />
                </>
              )}
              {agents.length === 0 ? (
                <p className="text-muted-foreground">{t("outside.none")}</p>
              ) : (
                <>
                  <ul className="divide-y divide-border">
                    {agents.map((each) => (
                      <Row key={each.agent} each={each} />
                    ))}
                  </ul>
                  {agents.some((each) => !each.token) && (
                    <p className="text-muted-foreground">{t("outside.takeAwayHelp")}</p>
                  )}
                </>
              )}
            </>
          )}
        </Loaded>
      )}
    </section>
  );
}
