// Settings, From Claude: the scheduled tasks of Claude, what a Heinzel would need for one, and the press that lets it do
// that task beside the old one (ADR 0250). hz switches nothing off at Claude; the person does, once they have compared.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useId, useState } from "react";
import { useNavigate } from "react-router";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { Loaded } from "@/components/common";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/card";
import type { Full } from "@/heinzel/jobs/types";
import { lines, seen } from "@/heinzel/jobs/words";
import { format, t } from "@/i18n";

type Schemas = components["schemas"];
type Task = Full<Schemas["ScheduledTask"]>;
type Tasks = Full<Schemas["ScheduledTasks"]>;
type Plan = Full<Schemas["TakeoverPlan"]>;
type Compared = Full<Schemas["Compared"]>;
type Result = Compared["claude"][number];

const useTasks = () =>
  useQuery({
    queryKey: keys.heinzel.takeover.list,
    queryFn: async () => (await unwrap(api.GET("/heinzel/claude-tasks"))) as Tasks,
    retry: false,
  });

/** Whatever was pressed, the list, the plans and the comparison are read again. */
function usePress<Given>(press: (given: Given) => Promise<unknown>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: press,
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.takeover.all }),
  });
}

const Problem = ({ error }: { error: Error | null }) => error && <p role="alert">{error.message}</p>;

function Part({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="space-y-1">
      <h6 id={id} className="font-medium">
        {title}
      </h6>
      {children}
    </section>
  );
}

function Text({ label, children }: { label: string; children: string }) {
  return (
    <section
      aria-label={label}
      // biome-ignore lint/a11y/noNoninteractiveTabindex: a box that scrolls is reached by the keyboard
      tabIndex={0}
      className="max-h-48 overflow-y-auto whitespace-pre-wrap rounded-md border border-border p-2 [overflow-wrap:anywhere]"
    >
      {lines(children)}
    </section>
  );
}

function PlanOf({ task }: { task: Task }) {
  const plan = useQuery({
    queryKey: keys.heinzel.takeover.plan(task.key),
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/claude-task", { params: { query: { key: task.key } } }))) as Plan,
    retry: false,
  });
  return <Loaded query={plan}>{(found) => <ReadPlan plan={found} />}</Loaded>;
}

function ReadPlan({ plan }: { plan: Plan }) {
  const take = usePress(async () =>
    unwrap(api.POST("/heinzel/take-over", { body: { key: plan.task.key, digest: plan.digest } })),
  );
  return (
    <div className="space-y-3 pt-2">
      <Part title={t("takeover.does")}>
        <Text label={t("takeover.does")}>{plan.task.prompt}</Text>
        {plan.skill && <p className="text-muted-foreground">{t("takeover.long")}</p>}
      </Part>
      <Part title={t("takeover.when")}>
        <p>{seen(plan.when)}</p>
        {plan.new_when && (
          <p className="text-muted-foreground">
            {plan.same_times ? t("takeover.sameTimes") : t("takeover.otherTimes", { when: plan.new_when })}
          </p>
        )}
      </Part>
      <Part title={t("takeover.needs")}>
        {plan.needs.length === 0 ? (
          <p className="text-muted-foreground">{t("takeover.needsNothing")}</p>
        ) : (
          <ul className="space-y-1.5">
            {plan.needs.map((need) => (
              <li key={`${need.kind} ${need.what}`} className="[overflow-wrap:anywhere]">
                <Badge tone={need.has ? "ok" : "warn"}>{t(need.has ? "takeover.has" : "takeover.missing")}</Badge>{" "}
                {seen(need.what)}
                {need.says && <p className="text-muted-foreground">{seen(need.says)}</p>}
              </li>
            ))}
          </ul>
        )}
      </Part>
      <ul className="list-disc space-y-0.5 pl-4 text-muted-foreground">
        {plan.limits.map((limit) => (
          <li key={limit}>{limit}</li>
        ))}
      </ul>
      {plan.job === null ? (
        <p role="alert">{seen(plan.problem)}</p>
      ) : (
        <>
          <hr className="border-border" />
          <div className="space-y-1">
            <p className="text-muted-foreground">{t("takeover.after")}</p>
            <Problem error={take.error} />
            <Button type="button" size="sm" disabled={take.isPending} onClick={() => take.mutate(undefined)}>
              {t(plan.needs.every((need) => need.has) ? "takeover.take" : "takeover.takeAnyway")}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

function Results({ title, results, none }: { title: string; results: Result[]; none: string }) {
  return (
    <Part title={title}>
      {results.length === 0 && <p className="text-muted-foreground">{none}</p>}
      {results.map((each) => (
        <div key={each.at} className="space-y-1">
          <p className="text-muted-foreground">
            {format.dateTime(each.at)}
            {each.went && ` · ${seen(each.went)}`}
          </p>
          {each.text && <Text label={`${title}, ${format.dateTime(each.at)}`}>{each.text}</Text>}
        </div>
      ))}
    </Part>
  );
}

/** Milliseconds to the next look: soon while the Heinzel's first run goes on, for 5 minutes at most, as a run may take.
 * Each look can cost hz a walk through all of Claude's session files, so a run that has ended is looked at seldom. */
function nextLook(found: Compared | undefined, looks: number): number {
  const newest = found?.heinzel[0];
  const ended = newest !== undefined && newest.seconds !== null;
  return ended || looks > 100 ? 60_000 : 3_000;
}

function Compare({ task }: { task: Task }) {
  const both = useQuery({
    queryKey: keys.heinzel.takeover.compared(task.key),
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/compare-takeover", { params: { query: { key: task.key } } }))) as Compared,
    refetchInterval: ({ state }) => nextLook(state.data, state.dataUpdateCount),
    retry: false,
  });
  return (
    <Loaded query={both}>
      {({ heinzel, claude, problem }) => (
        <div className="grid gap-4 pt-2 sm:grid-cols-2">
          <Results
            title={t("takeover.results", { name: seen(task.heinzel) })}
            results={heinzel}
            none={t("takeover.noResult")}
          />
          <Results title={t("takeover.resultsOld")} results={claude} none={problem || t("takeover.noResult")} />
        </div>
      )}
    </Loaded>
  );
}

/** Whether the old one and the Heinzel both run for certain; when hz couldn't read one of them, it can't tell. */
const bothRun = ({ state, on, paused, problem }: Task) => state === "trial" && on && !paused && !problem;

/** Where a task stands, in a sentence. */
function standing(task: Task): string {
  const { state, proposed_by } = task;
  const name = seen(task.heinzel);
  if (state === "proposed") return t("takeover.state.proposed", { agent: seen(proposed_by) });
  if (state === "trial") return t(bothRun(task) ? "takeover.state.trial" : "takeover.state.alone", { name });
  if (state !== "moved") return t("takeover.state.found");
  return t(task.problem ? "takeover.state.unread" : "takeover.state.moved", { name }); // with a problem hz can't tell
}

function Row({ task }: { task: Task }) {
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const putAway = usePress(async () => unwrap(api.POST("/heinzel/put-away-takeover", { body: { key: task.key } })));
  const isOff = usePress(async () => unwrap(api.POST("/heinzel/old-task-is-off", { body: { key: task.key } })));
  const title = seen(task.title);
  const taken = task.session_id !== null;
  const trial = task.state === "trial";
  return (
    <li className="px-3 py-2">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1 basis-56 [overflow-wrap:anywhere]">
          <p className="font-medium">{title}</p>
          <p className="text-muted-foreground">
            {[t(`takeover.where.${task.source}`), seen(task.when), !task.on && t("takeover.off")]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <p>{standing(task)}</p>
          {task.paused && <p>{t("takeover.paused", { name: seen(task.heinzel) })}</p>}
          {task.changed && <p>{t("takeover.changed")}</p>}
          {task.problem && <p>{seen(task.problem)}</p>}
          {bothRun(task) && (
            <p className="text-muted-foreground">{t(task.sees ? "takeover.next" : "takeover.nextTold")}</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {task.state === "proposed" && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-label={t("takeover.putAwayOf", { title })}
              disabled={putAway.isPending}
              onClick={() => putAway.mutate(undefined)}
            >
              {t("takeover.putAway")}
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-expanded={open}
            aria-label={t(taken ? "takeover.compareOf" : "takeover.lookAt", { title })}
            onClick={() => setOpen(!open)}
          >
            {t(taken ? "takeover.compare" : "takeover.look")}
          </Button>
          {taken && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => void navigate(`/heinzel/${task.session_id}`)}
            >
              {t("takeover.open", { name: seen(task.heinzel) })}
            </Button>
          )}
          {trial && task.on && !task.sees && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={isOff.isPending}
              onClick={() => isOff.mutate(undefined)}
            >
              {t("takeover.isOff")}
            </Button>
          )}
        </div>
      </div>
      <Problem error={putAway.error ?? isOff.error} />
      {open && (taken ? <Compare task={task} /> : <PlanOf task={task} />)}
    </li>
  );
}

export function ScheduledTasks() {
  const title = useId();
  const tasks = useTasks();
  return (
    <section aria-labelledby={title} className="mb-6 space-y-2 text-sm">
      <h4 id={title} className="text-ui font-medium">
        {t("takeover.title")}
      </h4>
      <p className="text-muted-foreground">{t("takeover.about")}</p>
      {tasks.isError ? (
        <p role="alert">{t("takeover.unavailable")}</p>
      ) : (
        <Loaded query={tasks}>
          {(found) => (
            <>
              {found.problems.map((problem) => (
                <p key={problem}>{problem}</p>
              ))}
              {found.tasks.length === 0 ? (
                <p className="text-muted-foreground">{t("takeover.none")}</p>
              ) : (
                <ul className="divide-y divide-border rounded-lg border border-border">
                  {found.tasks.map((task) => (
                    <Row key={task.key} task={task} />
                  ))}
                </ul>
              )}
            </>
          )}
        </Loaded>
      )}
    </section>
  );
}
