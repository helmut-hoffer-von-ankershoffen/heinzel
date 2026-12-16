// The control of one setting in Settings, chosen by its JSON Schema (`hz system config show`): a switch, a list of
// choices, a number, a time zone picker, chips for a list of words, a table for a list of tables, or text. A change
// is saved at once with `hz system config set` as TOML; the server's validation error shows under the setting.
import { useMutation } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { api, type SchemaSettingInfo, unwrap as unwrapResponse } from "@/api/client";
import { useConfig, useSetSetting } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { useAutoUpdateHeld } from "@/features/runtime/updates/autoUpdateApi";
import { CHANNEL_KEY } from "@/features/runtime/updates/channel";
import { TEAM_SHORT_NAME_KEY, useTeamShortName } from "@/features/team/shortName";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { pendingSettings, usePendingSettings } from "./pendingSettings";
import { SchemaValue } from "./SchemaValue";
import { controlFor, type JsonSchema, toToml, unwrap } from "./settingSchema";
import { inWords } from "./settingsSections";
import { UpdateChannelRow } from "./UpdateChannelRow";

const label = inWords;

type SwitchProps = { id?: string; labelledBy?: string; on: boolean; disabled: boolean; onToggle: () => void };

export function Switch({ id, labelledBy, on, disabled, onToggle }: SwitchProps) {
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={labelledBy}
      disabled={disabled}
      onClick={onToggle}
      // On touch the hit area grows to 44 px around the same 40 x 24 switch; the row's layout stays.
      className="relative flex h-6 w-10 shrink-0 items-center justify-center disabled:opacity-50 pointer-coarse:after:absolute pointer-coarse:after:-inset-x-0.5 pointer-coarse:after:-inset-y-2.5 pointer-coarse:after:content-['']"
    >
      <span
        aria-hidden
        className={cn(
          "relative block h-6 w-10 shrink-0 rounded-full transition-colors",
          on ? "bg-switch" : "bg-accent",
        )}
      >
        <span
          className={cn(
            "absolute top-0.5 left-0.5 size-5 rounded-full bg-white shadow transition-transform",
            on && "translate-x-4",
          )}
        />
      </span>
    </button>
  );
}

/** The text `hz system config set` takes for a value: TOML for numbers, booleans and lists, a string as it is. */
function asConfig(value: unknown): string {
  return typeof value === "string" ? value : toToml(value);
}

const AUTO_UPDATE = "hz.auto_update";

export function Row({ setting }: { setting: SchemaSettingInfo }) {
  const key = `${setting.section}.${setting.key}`;
  if (key === AUTO_UPDATE) return <AutoUpdateRow setting={setting} />;
  if (key === TEAM_SHORT_NAME_KEY) return <TeamShortNameRow setting={setting} />;
  if (key === CHANNEL_KEY) return <UpdateChannelRow setting={setting} />;
  return <SettingRowEditor setting={setting} managed={null} />;
}

/** Automatic updates never run while hz runs for development: its switch is off, disabled, and says why. */
function AutoUpdateRow({ setting }: { setting: SchemaSettingInfo }) {
  return <SettingRowEditor setting={setting} managed={useAutoUpdateHeld()} />;
}

function TeamShortNameRow({ setting }: { setting: SchemaSettingInfo }) {
  const { suggestion } = useTeamShortName();
  return <SettingRowEditor setting={setting} managed={null} suggestion={suggestion} />;
}

function SettingRowEditor({
  setting,
  managed,
  suggestion,
}: {
  setting: SchemaSettingInfo;
  managed: string | null;
  suggestion?: string;
}) {
  const save = useSetSetting();
  const key = `${setting.section}.${setting.key}`;
  // A change that needs a restart waits in the dialog's one list (SettingsRestartBar) until Restart and apply, so
  // several are applied with one restart. It was made against the server value it saw: when that changes elsewhere
  // meanwhile, the change is dropped and says so, never saved over the newer value.
  const pending = usePendingSettings();
  const staged = pending.changes.find((change) => change.key === key);
  const dropped = pending.dropped.includes(key);
  const serverValue = JSON.stringify(setting.value ?? null);
  useEffect(() => pendingSettings.observe(key, serverValue), [key, serverValue]);
  const fromEnv = setting.source === "env";
  const ownValue = setting.source === "user";
  const value = setting.value ?? setting.default;
  const inputId = useId();
  const schema = (setting.json_schema ?? null) as JsonSchema | null;
  const title = unwrap(schema ?? undefined)?.title ?? label(setting.key);
  const control = controlFor(schema);
  const unit = unwrap(schema ?? undefined)?.["x-unit"];
  const secret = control.kind === "secret";
  // Lists get the row's whole width, under the label; single values sit on its right.
  const catalog = schema?.["x-feature-catalog"];
  const wide =
    !!catalog ||
    control.kind === "table" ||
    control.kind === "chips" ||
    control.kind === "object" ||
    (control.kind === "installed" && control.multiple);
  const featureOverride = !!catalog && (setting.source === "project" || setting.source === "explicit");
  const disabled = fromEnv || featureOverride || managed !== null || save.isPending || pending.saving;
  const controlled = fromEnv || featureOverride || managed !== null;
  useEffect(() => {
    if (controlled) pendingSettings.drop(key);
  }, [controlled, key]);
  // A live setting needs no restart: the server reads it again by itself, so a change is saved at once.
  const live = schema?.["x-live"] === true;
  const commit = (next: unknown) => {
    if (live) {
      save.mutate({
        key,
        value: next === null ? null : key === TEAM_SHORT_NAME_KEY ? toToml(next) : asConfig(next),
      });
      return;
    }
    pendingSettings.stage(
      {
        key,
        title,
        value: next,
        text: next === null ? null : control.kind === "text" && typeof next === "string" ? next : toToml(next),
        over: serverValue,
        // Secret values are excluded: the backend never exposes them in its loaded-settings proof.
        expected: secret
          ? null
          : {
              section: setting.section,
              key: setting.key,
              value: next === null ? (setting.default ?? null) : normalizeSettingValue(next, schema),
            },
      },
      // A secret is never known here, so a new one is always a change.
      secret ? undefined : next === null ? setting.value : value,
    );
  };
  const selection = staged === undefined ? value : staged.value;
  const selected = Array.isArray(selection) ? selection : [];
  const editor = catalog ? (
    <div className="space-y-3">
      {Object.entries(catalog).map(([name, description]) => (
        <div key={name} className="flex items-start justify-between gap-4">
          <div>
            <p className="text-ui">{label(name)}</p>
            <p className="text-sm text-muted-foreground">{description}</p>
          </div>
          <Switch
            labelledBy={`${inputId}-${name}`}
            on={selected.includes(name)}
            disabled={disabled}
            onToggle={() =>
              commit(selected.includes(name) ? selected.filter((item) => item !== name) : [...selected, name])
            }
          />
          <span id={`${inputId}-${name}`} className="sr-only">
            {label(name)}
          </span>
        </div>
      ))}
    </div>
  ) : secret ? (
    <SecretValue id={inputId} disabled={disabled} onCommit={commit} />
  ) : typeof value === "boolean" || control.kind === "switch" ? (
    <Switch
      id={inputId}
      on={selection === true && managed === null}
      disabled={disabled}
      onToggle={() => commit(selection !== true)}
    />
  ) : schema && control.kind !== "text" ? (
    <SchemaValue
      id={wide ? undefined : inputId}
      label={title}
      schema={schema}
      control={control}
      // A change waiting for "Restart and apply" shows as chosen, not the value still in effect.
      value={selection}
      disabled={disabled}
      onChange={commit}
    />
  ) : (
    <TextValue
      id={inputId}
      value={
        staged !== undefined
          ? staged.value === null
            ? ""
            : asConfig(staged.value)
          : setting.value === null || setting.value === undefined
            ? ""
            : asConfig(setting.value)
      }
      placeholder={
        suggestion ||
        (setting.default === null || setting.default === undefined ? t("settings.notSet") : asConfig(setting.default))
      }
      numeric={typeof value === "number"}
      disabled={disabled}
      className={key === TEAM_SHORT_NAME_KEY ? "text-base sm:text-sm" : undefined}
      onCommit={(text) => commit(text === "" ? null : text)}
    />
  );
  const reset = ownValue && !fromEnv && (
    <Button
      type="button"
      size="sm"
      variant="ghost"
      disabled={disabled}
      title="Remove your user override"
      onClick={() => commit(null)}
      className="text-muted-foreground"
    >
      {t("settings.reset")}
    </Button>
  );
  return (
    <li className="border-b border-border/70 py-4 last:border-b-0">
      <div className="flex flex-wrap items-start gap-x-6 gap-y-2 max-sm:flex-col">
        <div className="min-w-0 flex-[1_1_16rem] max-sm:flex-auto">
          {wide ? (
            <p id={inputId} className="text-ui">
              {title}
            </p>
          ) : (
            <label htmlFor={inputId} className="text-ui">
              {title}
            </label>
          )}
          <p className="mt-0.5 text-sm text-muted-foreground">{managed ?? setting.description}</p>
          {fromEnv && <p className="mt-1 text-xs text-warn">{t("settings.fromEnv", { env: setting.env })}</p>}
          {featureOverride && <p className="mt-1 text-xs text-warn">{t("settings.featureOverride")}</p>}
          {staged !== undefined && <p className="mt-1 text-xs text-warn">{t("settings.pending.mark")}</p>}
          {dropped && (
            <p role="status" className="mt-1 text-xs text-warn">
              {t("settings.stagedDropped")}
            </p>
          )}
          {save.error && (
            <p role="alert" className="mt-1 text-xs text-bad">
              {save.error.message}
            </p>
          )}
        </div>
        <div className="flex min-w-0 max-w-full shrink-0 flex-wrap items-center gap-2 pt-0.5 max-sm:w-full">
          {reset}
          {!wide && editor}
          {control.kind === "path" && <PathReveal settingKey={key} value={value} saving={save.isPending} />}
          {unit && unit !== "hour-of-day" && <span className="text-sm text-muted-foreground">{unit}</span>}
        </div>
      </div>
      {wide && (
        // biome-ignore lint/a11y/useSemanticElements: a group of controls named by the setting's label
        <div role="group" aria-labelledby={inputId} className="mt-3">
          {editor}
        </div>
      )}
    </li>
  );
}

function normalizeSettingValue(value: unknown, schema: JsonSchema | null): unknown {
  const type = unwrap(schema ?? undefined)?.type;
  if (typeof value === "string" && (type === "integer" || type === "number")) {
    const number = Number(value);
    return Number.isFinite(number) ? number : value;
  }
  return value;
}

type TextValueProps = {
  id: string;
  value: string;
  placeholder: string;
  numeric: boolean;
  disabled: boolean;
  className?: string;
  onCommit: (text: string) => void;
};

/** A value edited in place and saved on Enter or when leaving the field; Escape restores it. */
function TextValue({ id, value, placeholder, numeric, disabled, className, onCommit }: TextValueProps) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  const commit = () => {
    if (text.trim() !== value) onCommit(text.trim());
  };
  return (
    <input
      id={id}
      value={text}
      inputMode={numeric ? "decimal" : undefined}
      placeholder={placeholder}
      disabled={disabled}
      onChange={(event) => setText(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
        if (event.key === "Escape") {
          event.stopPropagation();
          setText(value);
        }
      }}
      className={cn(
        "h-8 rounded-lg border border-border bg-input px-2.5 text-sm outline-none placeholder:text-muted-foreground focus:border-muted-foreground/50 disabled:opacity-50",
        numeric ? "w-24 text-right" : "w-60 max-md:w-40",
        className,
      )}
    />
  );
}

/** A secret report contains a mask, never an editable replacement value. Save only an explicit new entry. */
function SecretValue({ id, disabled, onCommit }: { id: string; disabled: boolean; onCommit: (text: string) => void }) {
  const [text, setText] = useState("");
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (text) {
          onCommit(text);
          setText("");
        }
      }}
      className="flex items-center gap-2"
    >
      <input
        id={id}
        type="password"
        autoComplete="new-password"
        value={text}
        disabled={disabled}
        placeholder="Enter a replacement"
        onChange={(event) => setText(event.target.value)}
        className="h-8 w-40 rounded-lg border border-border bg-input px-2 text-sm"
      />
      <Button type="submit" size="sm" variant="outline" disabled={disabled || !text}>
        Save
      </Button>
    </form>
  );
}

/** Only the private web operation may open the server machine's file manager, after an explicit click. */
function PathReveal({ settingKey, value, saving }: { settingKey: string; value: unknown; saving: boolean }) {
  const config = useConfig();
  const reveal = useMutation({
    mutationFn: () =>
      unwrapResponse(api.POST("/system/config/reveal-setting", { params: { query: { key: settingKey } } })),
  });
  if (!config.data?.can_reveal || typeof value !== "string" || !value) return null;
  return (
    <span>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        disabled={saving || reveal.isPending}
        onClick={() => reveal.mutate()}
        aria-label={`Show in ${config.data.file_manager}: ${settingKey}`}
      >
        Show in {config.data.file_manager}
      </Button>
      {(reveal.data || reveal.error) && (
        <span role={reveal.error ? "alert" : "status"} className="block text-xs text-muted-foreground">
          {reveal.error?.message ?? reveal.data?.message}
        </span>
      )}
    </span>
  );
}
