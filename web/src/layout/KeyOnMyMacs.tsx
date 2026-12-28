// "Use it on my other Macs too": one AI key on all of the person's Macs, through iCloud Keychain (ADR 0212). The Mac
// app moves the key; this page only shows who has it and takes the presses.
import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, type Trash2, Undo2, X } from "lucide-react";
import { useId, useState } from "react";
import type { SchemaAccessOption } from "@/api/client";
import { keys } from "@/api/keys";
import { useConfig, useInfo } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Switch } from "@/components/ui/switch";
import { localMacClient } from "@/features/runtime/updates/desktopCountdown";
import { t } from "@/i18n";
import { timeOfDay } from "@/lib/dayTime";
import { dollars, type Limits, limitsIn } from "./aiLimits";
import {
  actOnSharedKey,
  onDay,
  pressSharedKey,
  type SharedKeyAct,
  SharedKeyError,
  type SharedKeyFacts,
  sharedKeyFacts,
  sharesKeys,
} from "./sharedKey";

/** Who has the key; asked again while it is shown, because another Mac answers when its app next looks. */
export function useSharedKey(option: SchemaAccessOption) {
  return useQuery({
    queryKey: keys.ai.access.shared(option.name),
    queryFn: () => sharedKeyFacts(option.name),
    enabled: sharesKeys() && option.key != null,
    refetchInterval: 30_000,
    refetchOnWindowFocus: "always",
    staleTime: 5_000,
    retry: false,
  });
}

/** One act the person pressed: the press first, then what has to hold before it, then the act. */
export function useSharedKeyAct(option: SchemaAccessOption) {
  const client = useQueryClient();
  return useMutation({
    mutationKey: keys.ai.access.shared(option.name),
    mutationFn: async ({ act, before }: { act: SharedKeyAct; before?: () => Promise<boolean> }) => {
      const press = await pressSharedKey(act, option.name);
      if (before && !(await before())) return null;
      return actOnSharedKey(act, option.name, press);
    },
    onSettled: () => client.invalidateQueries({ queryKey: keys.ai.access.all }),
  });
}

/** Whether such an act runs now, wherever on the page it was pressed. */
export const useSharedKeyBusy = (option: SchemaAccessOption) =>
  useIsMutating({ mutationKey: keys.ai.access.shared(option.name) }) > 0;

/** The key another Mac shares, with one button. `keepLimits` makes the limits shown those in force, or says no. */
export function SharedKeyOffer({
  option,
  limits,
  keepLimits,
  disabled = false,
}: {
  option: SchemaAccessOption;
  limits: Limits;
  keepLimits?: () => Promise<boolean>;
  disabled?: boolean;
}) {
  const facts = useSharedKey(option).data;
  const take = useSharedKeyAct(option);
  const config = useConfig();
  const [changed, setChanged] = useState(false);
  if (!facts?.offer?.newer) return null;
  const { from, at } = facts.offer;
  // The limits this line names must be the ones that hold: somebody may have raised one since the page read them.
  const asShown = async () => {
    const held = limitsIn((await config.refetch({ throwOnError: true })).data?.settings)?.limits;
    const same = held !== undefined && Object.entries(limits).every(([key, usd]) => held[key as keyof Limits] === usd);
    setChanged(!same);
    return same;
  };
  return (
    <div data-shared-key="offer" className="rounded-md border border-primary/60 px-3 py-2 text-sm">
      <p>{t(facts.here ? "sharedKey.newer" : "sharedKey.offer", { title: option.title, from, day: onDay(at) })}</p>
      {!keepLimits && (
        <p className="mt-0.5 text-ui-sm text-muted-foreground">
          {t("sharedKey.limits", {
            all: dollars(limits.all_month_max_usd),
            each: dollars(limits.session_max_usd),
            answer: dollars(limits.message_max_usd),
            day: dollars(limits.jobs_day_max_usd),
          })}
        </p>
      )}
      {(take.error || changed) && (
        <p role="alert" className="mt-0.5 text-bad">
          {take.error?.message ?? t("aiAccess.setup.otherLimits")}
        </p>
      )}
      <PaneActions words="all">
        <PaneAction
          key="take"
          icon={KeyRound}
          type="button"
          primary
          disabled={disabled || take.isPending}
          onClick={() => take.mutate({ act: "take", before: keepLimits ?? asShown })}
        >
          {take.isPending ? t("sharedKey.taking") : t("sharedKey.take")}
        </PaneAction>
      </PaneActions>
    </div>
  );
}

/** The switch, what macOS will ask, the sum, and every Mac with its copy. */
export function KeyOnMyMacs({
  option,
  typing,
  wanted,
  onWanted,
  allMonth,
  busy,
}: {
  option: SchemaAccessOption;
  /** A new key is in the field: the switch then says what "Keep this key" does with it. */
  typing: boolean;
  wanted: boolean;
  onWanted: (on: boolean) => void;
  allMonth: number;
  busy: boolean;
}) {
  const label = useId();
  const info = useInfo();
  const shared = useSharedKey(option);
  const act = useSharedKeyAct(option);
  const [asking, setAsking] = useState(false);
  const kept = option.key === "kept";
  if (!sharesKeys())
    return kept && /^macOS/i.test(String(info.data?.platform ?? "")) ? (
      <p className="text-ui-sm text-muted-foreground">
        {t(localMacClient() ? "sharedKey.no.build" : "sharedKey.needsApp")}
      </p>
    ) : null;
  // An AI whose key hz can't name has nothing to share.
  if (shared.error instanceof SharedKeyError && shared.error.problem === "hz") return null;
  if (shared.error) return <p className="text-ui-sm text-muted-foreground">{shared.error.message}</p>;
  const facts = shared.data;
  if (!facts) return null;
  const on = facts.offer?.used === true;
  // One that was shared before hz kept its keys elsewhere can still be taken back.
  if (!facts.readable && !on)
    return (
      <div data-shared-key="elsewhere" className="flex flex-col gap-1.5">
        <p className="text-ui-sm text-muted-foreground">{t("sharedKey.no.elsewhere")}</p>
        <Copies facts={facts} />
      </div>
    );
  const later = typing || !kept;
  const checked = later ? wanted || on : on;
  const toggle = () => {
    act.reset();
    if (on) setAsking((open) => !open);
    else if (later) onWanted(!wanted);
    else act.mutate({ act: "share" });
  };
  return (
    <div data-shared-key="switch" className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between gap-3 text-sm">
        <span id={label}>{t("sharedKey.switch")}</span>
        <Switch labelledBy={label} on={checked} disabled={busy || act.isPending} onToggle={toggle} />
      </div>
      {!on && !later && <p className="text-ui-sm text-muted-foreground">{t("sharedKey.macosAsks")}</p>}
      {asking && on && (
        <TakeBack
          text={t("sharedKey.backText", { who: option.goes_to || t("sharedKey.issuer") })}
          busy={act.isPending}
          choices={[{ act: "back", label: t("sharedKey.back"), icon: Undo2 }]}
          onChoose={(chosen) => act.mutate({ act: chosen }, { onSuccess: () => setAsking(false) })}
          onCancel={() => setAsking(false)}
        />
      )}
      {act.error && (
        <p role="alert" className="text-sm text-bad">
          {act.error.message}
        </p>
      )}
      {(checked || facts.offer?.newer) && <Sum facts={facts} allMonth={allMonth} />}
      <Copies facts={facts} />
    </div>
  );
}

/** Whether a Mac still has a shared key, also an older one or one that was taken back. */
const holds = (state: SharedKeyFacts["copies"][number]["state"]) => ["uses", "older", "waits"].includes(state);

/** What it may cost on all Macs together, from the field above. */
function Sum({ facts, allMonth }: { facts: SharedKeyFacts; allMonth: number }) {
  if (!Number.isFinite(allMonth) || allMonth <= 0) return null;
  const using = facts.copies.filter((copy) => holds(copy.state));
  const macs = Math.max(2, using.length + (using.some((copy) => copy.here) ? 0 : 1));
  return (
    <p data-shared-key="sum" className="text-ui-sm text-muted-foreground">
      {t("sharedKey.sum", { macs, each: dollars(allMonth), sum: dollars(allMonth * macs) })}
    </p>
  );
}

function Copies({ facts }: { facts: SharedKeyFacts }) {
  if (facts.copies.length === 0) return null;
  const waiting = facts.copies.some((copy) => copy.state === "waits");
  const left = !facts.offer && !waiting && facts.copies.every((copy) => copy.state === "gone");
  return (
    <>
      <ul data-shared-key="macs" className="flex flex-col gap-0.5 text-ui-sm text-muted-foreground">
        {facts.copies.map((copy) => (
          <li
            key={`${copy.name} ${copy.at}`}
            data-state={copy.state}
            className={copy.state === "waits" ? "text-warn" : ""}
          >
            {t(copy.here ? "sharedKey.macHere" : "sharedKey.mac", {
              name: copy.name,
              state: t(`sharedKey.state.${copy.state}`, { day: onDay(copy.at), time: timeOfDay(copy.at) }),
            })}
          </li>
        ))}
      </ul>
      <p className="text-ui-sm text-muted-foreground">
        {t(waiting ? "sharedKey.waiting" : left ? "sharedKey.left" : "sharedKey.through")} {t("sharedKey.typedThere")}
      </p>
    </>
  );
}

type Choice = { act: "back" | "here" | "everywhere"; label: string; icon: typeof Trash2 };

/** What taking a key back does, before it is done, with one button for each way. */
export function TakeBack<Act extends Choice["act"]>({
  text,
  choices,
  busy,
  onChoose,
  onCancel,
}: {
  text: string;
  choices: (Choice & { act: Act })[];
  busy: boolean;
  onChoose: (act: Act) => void;
  onCancel: () => void;
}) {
  return (
    <div data-shared-key="back" className="rounded-md border border-warn/50 bg-warn/5 px-3 py-2 text-sm">
      <p>{text}</p>
      <PaneActions words="all" className="flex-wrap">
        {choices.map((choice) => (
          <PaneAction
            key={choice.act}
            icon={choice.icon}
            type="button"
            disabled={busy}
            onClick={() => onChoose(choice.act)}
          >
            {choice.label}
          </PaneAction>
        ))}
        <PaneAction key="cancel" icon={X} type="button" disabled={busy} onClick={onCancel}>
          {t("sharedKey.cancel")}
        </PaneAction>
      </PaneActions>
    </div>
  );
}
