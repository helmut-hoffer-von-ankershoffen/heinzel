// `hz ai access use` as one visible choice next to the theme (ADR 0057): one card per option with its title, a status
// dot and one status line, an "In use" marker on the chosen one, a Set up button where hz can set it up here, and a
// test button that runs `hz ai access test` only when pressed, since a live check may cost a little. Picking an option
// applies at once: the running hz takes up the agent runner before its next call, so nothing asks for a restart.
// Commands are for people who want them: only inside each card's Details.
import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { FlaskConical, ListChecks, LogIn, RotateCw, Settings2, Trash2, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useRef, useState, useSyncExternalStore } from "react";
import type {
  SchemaAccessOption,
  SchemaAccessTestReport,
  SchemaChatGptSignInResult,
  SchemaOperationCall,
} from "@/api/client";
import { api, authorityMiddleware, unwrap } from "@/api/client";
import {
  useAiAccess,
  useAiKey,
  useConfig,
  useRemoveAiKey,
  useSetAiAccess,
  useSetAiKey,
  useSetSetting,
  useTestAiAccess,
  useTestAllAiModels,
} from "@/api/queries";
import { authorityEpoch, sessionToken, subscribeAuthority } from "@/api/token";
import { CopyCommand } from "@/components/common";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { ApplySteps, applyWithSteps } from "@/features/runtime/lifecycle/applySteps";
import { RestartApplyError, type RestartObservation } from "@/features/runtime/lifecycle/controller";
import { type MessageKey, t } from "@/i18n";
import {
  acknowledgePluginRestart,
  acquirePluginChange,
  completePluginRestart,
  forgetPluginRestart,
  retainPluginRestart,
} from "@/layout/pluginActivation";
import { PLANS } from "@/lib/operationPlans";
import { OperationRecoveryRequired, type Phase, requestDrivenOperation } from "@/lib/operationRun";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";

type Tone = "ok" | "idle" | "warn" | "bad";
const tone: Record<SchemaAccessOption["status"], Tone> = {
  "signed in": "ok",
  tested: "ok",
  "not signed in": "warn",
  "not tested": "idle",
  "test failed": "bad",
  "needs setup": "idle",
  error: "bad",
};
const DOT: Record<Tone, string> = { ok: "bg-ok", idle: "bg-muted-foreground/60", warn: "bg-warn", bad: "bg-bad" };
const WORD: Record<SchemaAccessOption["status"], MessageKey> = {
  "signed in": "aiAccess.state.signedIn",
  tested: "aiAccess.state.tested",
  "not signed in": "aiAccess.state.notSignedIn",
  "not tested": "aiAccess.state.notTested",
  "test failed": "aiAccess.state.testFailed",
  "needs setup": "aiAccess.state.needsSetup",
  error: "aiAccess.state.error",
};

export function AiAccessSetting() {
  const client = useQueryClient();
  const access = useAiAccess();
  const change = useSetAiAccess();
  const check = useTestAiAccess();
  const labelId = useId();
  const [setting, setSetting] = useState<SchemaAccessOption | null>(null);
  const options = access.data?.options ?? [];
  const note = change.error?.message ?? change.data?.note ?? access.data?.note;
  const tested = check.data;
  return (
    <div className="border-b border-border/70 py-3">
      <p id={labelId} className="text-ui">
        {t("aiAccess.title")}
      </p>
      <p className="mt-0.5 text-sm text-muted-foreground">{t("aiAccess.intro")}</p>
      {note && <p className="mt-1 text-sm text-warn">{note}</p>}
      {check.error && (
        <p role="alert" className="mt-1 text-sm text-bad">
          {check.error.message}
        </p>
      )}
      <div role="radiogroup" aria-labelledby={labelId} className="mt-3 flex flex-col gap-2">
        {options.map((option) => (
          <Option
            key={option.name}
            option={option}
            busy={change.isPending}
            testing={check.isPending && check.variables === option.name}
            result={tested?.name === option.name ? tested : undefined}
            onSelect={() => !option.in_use && change.mutate(option.name)}
            onTest={() => check.mutate(option.name)}
            onSetUp={() => {
              if (option.setup === "client") requestClientInstall(option, client);
              else setSetting(option);
            }}
          />
        ))}
      </div>
      {setting && <SetUpDialog option={current(setting, options)} onClose={() => setSetting(null)} />}
    </div>
  );
}

type OptionProps = {
  option: SchemaAccessOption;
  busy: boolean;
  testing: boolean;
  result?: SchemaAccessTestReport;
  onSelect: () => void;
  onTest: () => void;
  onSetUp: () => void;
};

/** The one status line: the state first, the one missing thing after it; never a command. */
export function statusLine(option: SchemaAccessOption): string {
  // A head older or newer than this page may send a state it doesn't know: show it as it came.
  const key = WORD[option.status] as MessageKey | undefined;
  const word = key ? t(key) : option.status;
  return option.needs ? t("aiAccess.needs", { state: word, needs: option.needs }) : word;
}

function Option({ option, busy, testing, result, onSelect, onTest, onSetUp }: OptionProps) {
  const detailId = useId();
  const usable = option.status !== "needs setup" && option.status !== "error";
  const settable = option.setup != null;
  return (
    <div
      data-option={option.name}
      className={cn("rounded-lg border border-border px-3 py-2", option.in_use && "border-primary bg-accent/40")}
    >
      {/* biome-ignore lint/a11y/useSemanticElements: a card of a radio group, with a status and a fix an input can't hold */}
      <button
        type="button"
        role="radio"
        aria-checked={option.in_use}
        aria-describedby={detailId}
        disabled={busy || (!usable && !option.in_use)}
        onClick={onSelect}
        className="w-full min-w-0 text-left [overflow-wrap:anywhere] disabled:opacity-60"
      >
        <span className="flex flex-wrap items-baseline gap-x-2">
          <span className="text-ui font-medium">{option.title}</span>
          {option.in_use && <span className="text-ui-sm text-primary">{t("aiAccess.inUse")}</span>}
        </span>
        <span className="mt-0.5 flex items-center gap-1.5 text-ui-sm">
          <span
            aria-hidden="true"
            data-tone={tone[option.status]}
            className={cn("size-2 rounded-full", DOT[tone[option.status]])}
          />
          <span data-status-line="">{statusLine(option)}</span>
        </span>
        <span id={detailId} className="block text-sm text-muted-foreground">
          {option.summary}
          {option.heinzels === false && ` ${t("aiAccess.notForHeinzels")}`}
          <span className="block">{goesTo(option)}</span>
        </span>
        {result && <TestResult result={result} />}
      </button>
      {(option.detail || option.fix) && (
        <details className="mt-1 text-ui-sm text-muted-foreground">
          <summary className="cursor-pointer select-none">{t("aiAccess.details")}</summary>
          {option.detail && <p className="mt-0.5 [overflow-wrap:anywhere]">{option.detail}</p>}
          {option.fix && <p className="mt-0.5 font-mono [overflow-wrap:anywhere]">{option.fix}</p>}
        </details>
      )}
      <PaneActions>
        {settable && (
          <PaneAction key="setup" icon={Settings2} onClick={onSetUp}>
            {option.setup === "plugin-model" && !signsInHere(option)
              ? t("aiAccess.pickModel", { title: option.title })
              : t("aiAccess.setUpOne", { title: option.title })}
          </PaneAction>
        )}
        <PaneAction key="test" icon={FlaskConical} disabled={testing || !usable} onClick={onTest}>
          {testing ? t("aiAccess.testing") : t("aiAccess.testOne", { title: option.title })}
        </PaneAction>
      </PaneActions>
    </div>
  );
}

function TestResult({ result }: { result: SchemaAccessTestReport }) {
  return (
    <span role="status" className={cn("mt-0.5 block text-sm", result.ok ? "text-ok" : "text-bad")}>
      {result.ok ? t("aiAccess.answered", { detail: result.detail }) : t("aiAccess.failed", { detail: result.detail })}
    </span>
  );
}

/** The most models one check of every model asks, as `hz ai access test --all` caps it. */
const MAX_MODELS_CHECKED = 24;
const OUTCOME_TONE = { answered: "text-ok", unanswered: "text-bad", skipped: "text-muted-foreground" } as const;
const OUTCOME_LABEL = {
  answered: "aiAccess.models.answered",
  unanswered: "aiAccess.models.unanswered",
  skipped: "aiAccess.models.skipped",
} as const satisfies Record<string, MessageKey>;

/** What `hz ai access test --all` found: how many answered and the tokens it took, then one line per model. */
function AllModelsResult({ result }: { result: SchemaAccessTestReport }) {
  const tokens = (result.input_tokens ?? 0) + (result.output_tokens ?? 0);
  return (
    <div role="status" className="flex flex-col gap-1 text-sm">
      <span className={result.ok ? "text-ok" : "text-bad"}>
        {t("aiAccess.models.testedAll", { detail: result.detail, tokens })}
      </span>
      <ul className="flex flex-col gap-0.5 font-mono text-ui-sm">
        {(result.models ?? []).map((row) => (
          <li key={row.model} data-model-test={row.model} className="flex gap-2">
            <span className="flex-1 [overflow-wrap:anywhere]">{row.model}</span>
            <span className={cn("font-sans", OUTCOME_TONE[row.outcome])}>{t(OUTCOME_LABEL[row.outcome])}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * The fields one option's set-up writes, as configuration keys; credentials never go here. The model field's
 * placeholder and list are the server's `suggested` models (the key's listing, else current defaults).
 */
const FIELDS: Record<"model" | "gateway", { key: string; label: MessageKey; placeholder: string; list?: string }[]> = {
  model: [{ key: "ai.access.model", label: "aiAccess.setup.model", placeholder: "", list: "models" }],
  gateway: [
    {
      key: "ai.access.gateway_status_command",
      label: "aiAccess.setup.statusCommand",
      placeholder: '["acme", "ai", "status", "--json"]',
    },
    {
      key: "ai.access.gateway_test_command",
      label: "aiAccess.setup.testCommand",
      placeholder: '["acme", "ai", "test"]',
    },
  ],
};

/** One small dialog over the settings: a title, a close button and its content. */
function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const titleId = useId();
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose });
  return (
    // biome-ignore lint/a11y/noStaticElementInteractions: a click on the backdrop closes it; Escape and the close button do for keyboards
    <div
      className="viewport-overlay fixed z-(--layer-modal) flex items-center justify-center bg-black/50 p-4"
      onMouseDown={onClose}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onMouseDown={(event) => event.stopPropagation()}
        className="flex w-[min(32rem,100%)] flex-col rounded-xl border border-border bg-popover p-4 shadow-2xl"
      >
        <header className="flex items-center">
          <h2 id={titleId} className="text-ui font-medium">
            {title}
          </h2>
          <div data-pane-chrome="" className="ml-auto">
            <PaneAction ghost icon={X} onClick={onClose}>
              {t("settings.close")}
            </PaneAction>
          </div>
        </header>
        <div className="mt-3 flex flex-col gap-3">{children}</div>
      </div>
    </div>
  );
}

/** The model picker shows the listing's current row, so what a test learns (a model that didn't answer) shows while it
 * is open; any other set-up keeps the row it opened with, so finishing it never swaps the dialog's body. */
function current(setting: SchemaAccessOption, options: SchemaAccessOption[]): SchemaAccessOption {
  if (setting.setup !== "plugin-model") return setting;
  return options.find((option) => option.name === setting.name && option.setup === "plugin-model") ?? setting;
}

function SetUpDialog({ option, onClose }: { option: SchemaAccessOption; onClose: () => void }) {
  const plugin = option.setup === "plugin-model";
  const title = t(plugin && !signsInHere(option) ? "aiAccess.pickModel" : "aiAccess.setUpOne", { title: option.title });
  let body: ReactNode = <FormSetup option={option} />;
  if (option.setup === "sign-in") body = <SignInSetup option={option} />;
  else if (plugin)
    body = (
      <>
        {option.key ? (
          <PluginKey option={option} />
        ) : (
          option.status === "not signed in" && <SignInSetup option={option} />
        )}
        <PluginModelSetup option={option} />
      </>
    );
  return (
    <Modal title={title} onClose={onClose}>
      <p className="text-sm">{goesTo(option)}</p>
      {body}
    </Modal>
  );
}

/** Which company reads along, said before anybody chooses the option or gives it a key. */
function goesTo(option: SchemaAccessOption): string {
  return option.goes_to ? t("aiAccess.goesTo", { who: option.goes_to }) : t("aiAccess.goesToUnknown");
}

/** Whether a plugin's option is signed in from here, so its button says "Set up" and not only "Pick a model". */
function signsInHere(option: SchemaAccessOption): boolean {
  return option.key != null || option.status === "not signed in";
}

/** The API key a plugin's option takes: typed here, kept by the plugin in the credentials store, never shown again. */
function PluginKey({ option }: { option: SchemaAccessOption }) {
  const [secret, setSecret] = useState("");
  const store = useSetAiKey(option.name);
  const remove = useRemoveAiKey(option.name);
  const busy = store.isPending || remove.isPending;
  const kept = option.key === "kept";
  const error = store.error ?? remove.error;
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!secret.trim() || busy) return;
        remove.reset();
        store.mutate(secret.trim(), { onSuccess: () => setSecret("") }); // gone from the page as soon as it is kept
      }}
    >
      <label className="flex flex-col gap-1 text-sm">
        {t("aiAccess.setup.key")}
        <input
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={secret}
          disabled={busy}
          placeholder={kept ? t("aiAccess.setup.keyStored") : ""}
          onChange={(event) => {
            store.reset();
            setSecret(event.target.value);
          }}
          className="rounded-md border border-border bg-background px-2 py-1 font-mono text-ui-sm"
        />
      </label>
      <p data-key-state="" className="text-ui-sm text-muted-foreground">
        {kept ? t("aiAccess.setup.keyKept") : t("aiAccess.setup.keyNote")}
      </p>
      {error && (
        <p role="alert" className="text-sm text-bad">
          {error.message}
        </p>
      )}
      <PaneActions align="end" words="all">
        {kept && (
          <PaneAction key="remove" icon={Trash2} type="button" disabled={busy} onClick={() => remove.mutate()}>
            {t("aiAccess.setup.removeKey")}
          </PaneAction>
        )}
        <PaneAction key="save" icon={Settings2} primary type="submit" disabled={busy || !secret.trim()}>
          {t("aiAccess.setup.saveKey")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}

/** A plugin's own models (ADR 0159): one radio per model it lists, an unavailable one marked but still pickable. */
function PluginModelSetup({ option }: { option: SchemaAccessOption }) {
  const client = useQueryClient();
  const save = useSetSetting();
  const check = useTestAiAccess();
  const [step, setStep] = useState("");
  const [confirming, setConfirming] = useState(false);
  const all = useTestAllAiModels(setStep);
  const unavailable = new Set(option.unavailable_models ?? []);
  const models = option.models ?? [];
  const [chosen, setChosen] = useState(option.model ?? "");
  const [saved, setSaved] = useState(false);
  const labelId = useId();
  const pick = async (model: string) => {
    setSaved(false);
    await save.mutateAsync({ key: "ai.access.plugin_model", value: model });
    setChosen(model);
    await client.invalidateQueries({ queryKey: ["ai", "access", "list"] });
    setSaved(true);
  };
  if (!models.length) {
    return <p className="text-sm text-muted-foreground">{t("aiAccess.models.none", { title: option.title })}</p>;
  }
  return (
    <div className="flex flex-col gap-3">
      <p id={labelId} className="text-sm text-muted-foreground">
        {t("aiAccess.models.intro", { title: option.title })}
      </p>
      <div role="radiogroup" aria-labelledby={labelId} className="flex flex-col gap-1">
        {models.map((model) => {
          const down = unavailable.has(model);
          return (
            <Button
              key={model}
              type="button"
              variant="outline"
              size="sm"
              role="radio"
              aria-checked={chosen === model}
              data-model={model}
              disabled={save.isPending}
              title={down ? t("aiAccess.models.unavailableNote", { title: option.title }) : model}
              onClick={() => void pick(model).catch(() => undefined)}
              className={cn(
                "w-full justify-start text-ui-sm font-normal",
                !option.model_titles?.[model] && "font-mono",
                chosen === model && "border-primary bg-accent/40",
              )}
            >
              <span className="flex-1 text-left [overflow-wrap:anywhere]">{option.model_titles?.[model] ?? model}</span>
              {down && <span className="font-sans text-warn">{t("aiAccess.models.unavailable")}</span>}
            </Button>
          );
        })}
      </div>
      {save.error && <p className="text-sm text-bad">{save.error.message}</p>}
      {saved && !save.error && <p className="text-sm text-ok">{t("aiAccess.models.saved")}</p>}
      {check.data && <TestResult result={check.data} />}
      {check.error && <p className="text-sm text-bad">{check.error.message}</p>}
      {all.isPending && (
        <p role="status" className="text-sm text-muted-foreground">
          {step || t("aiAccess.models.testingAll")}
        </p>
      )}
      {all.data && !all.isPending && <AllModelsResult result={all.data} />}
      {all.error && <p className="text-sm text-bad">{all.error.message}</p>}
      {confirming && (
        <div className="flex flex-col gap-2 rounded-md border border-border p-3">
          <p className="text-sm">
            {t("aiAccess.models.testAllCost", { count: Math.min(models.length, MAX_MODELS_CHECKED) })}
          </p>
          <PaneActions align="end" words="all">
            <PaneAction key="cancel" icon={X} type="button" onClick={() => setConfirming(false)}>
              {t("aiAccess.models.testAllCancel")}
            </PaneAction>
            <PaneAction
              key="confirm"
              primary
              icon={ListChecks}
              type="button"
              onClick={() => {
                setConfirming(false);
                setStep("");
                all.mutate(option.name);
              }}
            >
              {t("aiAccess.models.testAllConfirm")}
            </PaneAction>
          </PaneActions>
        </div>
      )}
      <PaneActions align="end" words="all">
        <PaneAction
          key="test-all"
          icon={ListChecks}
          type="button"
          disabled={all.isPending || check.isPending || confirming}
          onClick={() => setConfirming(true)}
        >
          {all.isPending ? t("aiAccess.models.testingAll") : t("aiAccess.models.testAll")}
        </PaneAction>
        <PaneAction
          key="test"
          icon={FlaskConical}
          type="button"
          disabled={!chosen || check.isPending || all.isPending}
          onClick={() => check.mutate(option.name)}
        >
          {check.isPending ? t("aiAccess.testing") : t("aiAccess.test")}
        </PaneAction>
      </PaneActions>
    </div>
  );
}

/** "Claude Sonnet 5.5" for `anthropic:claude-sonnet-5-5`, "GPT-5" for `openai:gpt-5`; none for an id it cannot read. */
export function plainModelName(model: string): string | undefined {
  const id = model.slice(model.indexOf(":") + 1);
  // An Anthropic id may end in its release date, which tells two releases of one version apart.
  const claude = /^claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?:-(\d{8}))?$/.exec(id);
  if (claude) {
    const [, family = "", major, minor, date] = claude;
    const version = minor === undefined ? major : `${major}.${minor}`;
    return `Claude ${family.charAt(0).toUpperCase()}${family.slice(1)} ${version}${date ? ` (${date})` : ""}`;
  }
  const gpt = /^gpt-(\d[a-z0-9.]*)(?:-([a-z]+))?$/.exec(id);
  if (gpt) return `GPT-${gpt[1]}${gpt[2] ? ` ${gpt[2]}` : ""}`;
  return undefined;
}

/** Model and gateway settings, and for the Model API its key, which goes only to the credentials store. */
function FormSetup({ option }: { option: SchemaAccessOption }) {
  const listId = useId();
  const save = useSetSetting();
  const check = useTestAiAccess();
  const kind = option.setup === "gateway" ? "gateway" : "model";
  const fields = FIELDS[kind];
  const suggested = option.suggested ?? [];
  const [values, setValues] = useState<Record<string, string>>({});
  // What is stored now: a field starts from it, listed or not, and is saved only when it is changed.
  const config = useConfig();
  const stored = Object.fromEntries(
    fields.map((field) => {
      const found = config.data?.settings.find((setting) => `${setting.section}.${setting.key}` === field.key);
      return [field.key, typeof found?.value === "string" ? found.value : ""];
    }),
  );
  const [saved, setSaved] = useState(false);
  const [secret, setSecret] = useState("");
  const keyState = useAiKey();
  const storeKey = useSetAiKey();
  const removeKey = useRemoveAiKey();
  const busy = save.isPending || storeKey.isPending;
  const edited = (key: string) => {
    const value = values[key]?.trim();
    return value !== undefined && value !== "" && value !== stored[key];
  };
  const changesSettings = fields.some((field) => edited(field.key));
  const hasEdits = changesSettings || (kind === "model" && !!secret.trim());
  const changed = () => {
    setSaved(false);
    check.reset();
  };
  const store = async () => {
    if (!hasEdits || busy) return;
    for (const field of fields) {
      const value = values[field.key]?.trim();
      if (value && edited(field.key)) await save.mutateAsync({ key: field.key, value });
    }
    if (kind === "model" && secret.trim()) {
      await storeKey.mutateAsync(secret.trim());
      setSecret(""); // gone from the page as soon as it is kept
    }
    setSaved(true);
  };
  const error = save.error ?? storeKey.error ?? removeKey.error;
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        void store().catch(() => undefined);
      }}
    >
      {fields.map((field, index) => (
        <label key={field.key} className="flex flex-col gap-1 text-sm">
          {t(field.label)}
          <input
            // biome-ignore lint/a11y/noAutofocus: the dialog opens to type its first field
            autoFocus={index === 0}
            list={field.list ? listId : undefined}
            value={values[field.key] ?? stored[field.key] ?? ""}
            placeholder={field.list ? (suggested[0] ?? "") : field.placeholder}
            disabled={busy}
            onChange={(event) => {
              changed();
              setValues({ ...values, [field.key]: event.target.value });
            }}
            className="rounded-md border border-border bg-background px-2 py-1 font-mono text-ui-sm"
          />
        </label>
      ))}
      <details className="text-sm text-muted-foreground">
        <summary className="cursor-pointer">When changes take effect</summary>
        <p className="mt-1">
          Saved model and gateway settings apply to the next test without a restart: the running Heinzel reads them
          again before each call. API keys are read again for each test.
        </p>
      </details>
      {kind === "model" && (
        <>
          <datalist id={listId}>
            {suggested.map((model) => (
              <option key={model} value={model} label={plainModelName(model)} />
            ))}
          </datalist>
          <label className="flex flex-col gap-1 text-sm">
            {t("aiAccess.setup.key")}
            <input
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={secret}
              disabled={busy}
              placeholder={keyState.data?.stored ? t("aiAccess.setup.keyStored") : ""}
              onChange={(event) => {
                changed();
                setSecret(event.target.value);
              }}
              className="rounded-md border border-border bg-background px-2 py-1 font-mono text-ui-sm"
            />
          </label>
          <p className="flex items-center gap-2 text-ui-sm text-muted-foreground">
            <span data-key-state="">
              {keyState.data?.stored ? t("aiAccess.setup.keyKept") : t("aiAccess.setup.keyNote")}
            </span>
            {keyState.data?.stored && (
              <span data-pane-chrome="">
                <PaneAction ghost icon={Trash2} type="button" onClick={() => removeKey.mutate()}>
                  {t("aiAccess.setup.removeKey")}
                </PaneAction>
              </span>
            )}
          </p>
        </>
      )}
      {error && <p className="text-sm text-bad">{error.message}</p>}
      {saved && !error && <p className="text-sm text-ok">{t("aiAccess.setup.saved")}</p>}
      {check.data && <TestResult result={check.data} />}
      {check.error && <p className="text-sm text-bad">{check.error.message}</p>}
      <PaneActions align="end" words="all">
        <PaneAction
          key="test"
          icon={FlaskConical}
          type="button"
          disabled={!saved || check.isPending}
          onClick={() => check.mutate(option.name)}
        >
          {check.isPending ? t("aiAccess.testing") : t("aiAccess.test")}
        </PaneAction>
        <PaneAction key="save" icon={Settings2} primary type="submit" disabled={busy || !hasEdits || saved}>
          {t("aiAccess.setup.save")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}

const CLIENT_INSTALL_PENDING = "hz.ai-client-install-pending.v1";
// The receipt survives reloads. Preserve the server's error too while this page is open.
let clientInstallError: string | null = null;

function clientInstallUncertain(): boolean {
  try {
    return window.sessionStorage.getItem(CLIENT_INSTALL_PENDING) !== null;
  } catch {
    return true;
  }
}

function clientInstallRecovery(message?: string): OperationRecoveryRequired {
  const unknown = t("plugins.operationUnknown");
  return new OperationRecoveryRequired(message ?? unknown, {
    message: unknown,
    help: t("plugins.operationUnknownHelp"),
    action: t("plugins.operationResolve"),
    confirm: t("plugins.operationResolveConfirm"),
    clear: () => {
      try {
        window.sessionStorage.removeItem(CLIENT_INSTALL_PENDING);
        clientInstallError = null;
      } catch {
        throw new Error(t("plugins.operationUnavailable"));
      }
    },
  });
}

/** Consent and progress for adding a client of hz itself, even after Settings unmounts. */
function requestClientInstall(option: SchemaAccessOption, client: QueryClient): void {
  const extra = option.client;
  if (extra !== "openai" && extra !== "anthropic") return;
  const call: SchemaOperationCall = {
    method: "POST",
    path: "/system/plugin/add-extra",
    query: { extra },
    command: `hz system plugin add-extra ${extra}`,
    summary: t("aiAccess.setUpOne", { title: option.title }),
    read_only: false,
    show_command: true,
  };
  let restart: RestartObservation | undefined;
  let phases: Phase[] = [];
  requestDrivenOperation(
    call,
    {
      consent: [t("aiAccess.client.confirm", { needs: option.needs }), t("aiAccess.client.why")],
      action: t("aiAccess.client.add"),
      runningTitle: t("aiAccess.client.runningTitle", { title: option.title }),
      doneTitle: t("lifecycle.phase.applied"),
      running: t("aiAccess.client.running"),
      run: async (report) => {
        if (!restart && clientInstallUncertain()) throw clientInstallRecovery(clientInstallError ?? undefined);
        // Reserve the environment from the first mutation through verification of the restarted server.
        const release = acquirePluginChange(restart);
        if (!release) throw new Error(t("pluginsPending.restartRequired"));
        const steps = new ApplySteps(
          (next) => {
            phases = next;
            report(next);
          },
          { write: t("aiAccess.client.write"), check: t("aiAccess.client.check") },
          restart ? phases : undefined,
          undefined,
          [...PLANS["ai.client.install"]],
        );
        try {
          await applyWithSteps(
            {
              resume: restart,
              change: async (signal) => {
                try {
                  window.sessionStorage.setItem(CLIENT_INSTALL_PENDING, "pending");
                } catch {
                  throw new Error(t("plugins.receiptStorageUnavailable"));
                }
                const answer = await unwrap(
                  api.POST("/system/plugin/add-extra", { params: { query: { extra } }, signal }),
                );
                if (
                  answer?.extra !== extra ||
                  typeof answer.done !== "boolean" ||
                  typeof answer.restart_required !== "boolean"
                )
                  throw new Error(t("plugins.notCompleted"));
                // An older server can return a receipt-only no-op before this process has loaded the client.
                return true;
              },
              options: {
                onObservation: (observation) => {
                  retainPluginRestart(observation);
                  restart = observation;
                },
                onAcknowledged: acknowledgePluginRestart,
                preserveTimeout: 10 * 60_000,
              },
            },
            steps,
          );
          completePluginRestart();
          window.sessionStorage.removeItem(CLIENT_INSTALL_PENDING);
          steps.mark("reload", "skipped");
          steps.mark("check", "running");
          await client.invalidateQueries({ queryKey: ["ai"] });
          steps.mark("check", "done");
        } catch (error) {
          if (restart && error instanceof RestartApplyError && error.kind === "stale") {
            forgetPluginRestart();
            restart = undefined;
          }
          // Once the install answered, a retry can observe its recorded restart without replaying either POST.
          if (restart) throw error;
          if (!clientInstallUncertain()) throw error;
          clientInstallError = error instanceof Error ? error.message : String(error);
          throw clientInstallRecovery(clientInstallError);
        } finally {
          steps.stop();
          release();
        }
      },
    },
    clientInstallUncertain() ? clientInstallRecovery(clientInstallError ?? undefined) : undefined,
  );
}

const SIGN_IN_OUTCOME: Record<SchemaChatGptSignInResult["outcome"], MessageKey> = {
  connected: "aiAccess.signIn.connected",
  declined: "aiAccess.signIn.declined",
  failed: "aiAccess.signIn.failed",
  cancelled: "aiAccess.signIn.cancelled",
  expired: "aiAccess.signIn.expired",
  "browser-unavailable": "aiAccess.signIn.browserUnavailable",
};

/** A local ChatGPT sign-in opens the system browser. Other sign-in methods keep their own setup instructions. */
function SignInSetup({ option }: { option: SchemaAccessOption }) {
  const access = useAiAccess();
  const epoch = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  const active = useRef<{ controller: AbortController; epoch: number } | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [outcome, setOutcome] = useState<SchemaChatGptSignInResult["outcome"]>();
  const current = access.data?.options.find((item) => item.name === option.name) ?? option;
  const local =
    option.name === "chatgpt" &&
    window.location.hostname === "127.0.0.1" &&
    window.location.protocol === "http:" &&
    sessionToken() != null;
  const step = local
    ? "aiAccess.signIn.localStep"
    : option.name === "chatgpt"
      ? "aiAccess.signIn.localRequired"
      : "aiAccess.signIn.step";
  useEffect(
    () => () => {
      if (active.current?.epoch === epoch) active.current.controller.abort();
    },
    [epoch],
  );

  const start = async () => {
    if (active.current) return;
    const controller = new AbortController();
    active.current = { controller, epoch };
    setWaiting(true);
    setOutcome(undefined);
    try {
      const result = await unwrap(
        api.POST("/ai/access/chatgpt-sign-in", { signal: controller.signal, middleware: authorityMiddleware(epoch) }),
      );
      if (!controller.signal.aborted) setOutcome(result.outcome);
    } catch {
      if (!controller.signal.aborted) setOutcome("failed");
    } finally {
      active.current = null;
      setWaiting(false);
      if (!controller.signal.aborted) void access.refetch();
    }
  };

  return (
    <>
      <p className="text-sm">{t(step, { title: option.title })}</p>
      <p data-status-line="" className="text-ui-sm text-muted-foreground">
        {statusLine(current)}
      </p>
      {(waiting || outcome) && (
        <p role="status" className="text-ui-sm">
          {t(waiting || !outcome ? "aiAccess.signIn.waiting" : SIGN_IN_OUTCOME[outcome])}
        </p>
      )}
      {current.fix && (
        <details className="text-ui-sm text-muted-foreground">
          <summary className="cursor-pointer select-none">{t("aiAccess.details")}</summary>
          <p className="mt-1">{t("aiAccess.signIn.details")}</p>
          <CopyCommand command={current.fix} />
        </details>
      )}
      <PaneActions align="end" words="all" className="flex-wrap">
        {waiting && (
          <PaneAction
            key="cancel"
            icon={X}
            type="button"
            onClick={() => {
              active.current?.controller.abort();
              setOutcome("cancelled");
            }}
          >
            {t("lifecycle.cancel")}
          </PaneAction>
        )}
        {!waiting && (
          <PaneAction
            key="again"
            icon={RotateCw}
            type="button"
            disabled={access.isFetching}
            onClick={() => access.refetch()}
          >
            {t("lifecycle.checkAgain")}
          </PaneAction>
        )}
        {local && !waiting && current.setup === "sign-in" && (
          <PaneAction key="sign-in" primary icon={LogIn} type="button" onClick={start}>
            {t("aiAccess.signIn.continue")}
          </PaneAction>
        )}
      </PaneActions>
    </>
  );
}
