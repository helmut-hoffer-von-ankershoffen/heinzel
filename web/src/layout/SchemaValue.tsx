// The editors a setting's schema picks (settingSchema.ts): each takes the value and hands back the next one, which
// the setting's row saves at once.
import { ArrowDown, ArrowUp, MapPin, Plus, X } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { useCapabilities, useInfo } from "@/api/queries";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useFieldText } from "@/lib/useFieldText";
import { cn } from "@/lib/utils";
import { Combobox } from "./Combobox";
import { asRow, type Control, controlFor, initial, type JsonSchema, ownZone, TIMEZONE, unwrap } from "./settingSchema";
import { displayName } from "./settingsSections";
import { cityOf, TimeZonePicker } from "./TimeZonePicker";

const field =
  "h-8 rounded-lg border border-border bg-input px-2 text-sm outline-none focus:border-muted-foreground/50 disabled:opacity-50";
const selectField = cn(field, "min-w-0 max-w-full pr-8");

const pad = (value: number | string) => (typeof value === "number" && value < 10 ? `0${value}` : String(value));
/** Hours read as times: 9 → 09:00; other numbers as they are. */
const shown = (value: number | string, hours: boolean) => (hours ? `${pad(value)}:00` : String(value));

type Props = {
  id?: string;
  label: string;
  schema: JsonSchema;
  control?: Control;
  value: unknown;
  disabled: boolean;
  onChange: (value: unknown) => void;
};

export function SchemaValue({ id, label, schema, control = controlFor(schema), value, disabled, onChange }: Props) {
  const metadata = unwrap(schema) ?? schema;
  const hours = metadata["x-unit"] === "hour-of-day";
  switch (control.kind) {
    case "duration":
      return <DurationValue {...{ id, label, value, disabled, onChange }} />;
    case "path":
      return (
        <Draft
          id={id}
          label={id ? undefined : label}
          value={typeof value === "string" ? value : ""}
          disabled={disabled}
          onCommit={onChange}
          className={cn(field, "w-60 max-md:w-40")}
        />
      );
    case "installed":
      return control.source === "adapters" ? (
        <AdapterChoices
          {...{
            id,
            label,
            schema,
            control,
            value,
            disabled,
            onChange,
          }}
        />
      ) : (
        <ModuleChoices
          {...{
            id,
            label,
            schema,
            control,
            value,
            disabled,
            onChange,
          }}
        />
      );
    case "choice": {
      const current = value === undefined || value === null ? "" : String(value);
      // A stored value the list doesn't have (an older version's, a hand-edited file) is shown as it is, never as the
      // first choice: the select would otherwise display another value than the one in effect.
      const unlisted = current !== "" && !control.options.some((option) => String(option) === current);
      return (
        <select
          id={id}
          aria-label={id ? undefined : label}
          value={current}
          disabled={disabled}
          onChange={(event) => {
            const picked = control.options.find((option) => String(option) === event.target.value);
            if (picked !== undefined) onChange(picked);
          }}
          className={selectField}
        >
          {current === "" && <option value="">{t("settings.notSet")}</option>}
          {unlisted && <option value={current}>{t("settings.unlisted", { value: current })}</option>}
          {control.options.map((option) => (
            <option key={String(option)} value={String(option)}>
              {metadata["x-labels"]?.[String(option)] ?? shown(option, hours)}
            </option>
          ))}
        </select>
      );
    }
    case "values":
      return <ValuesChoice {...{ id, label, control, value, disabled, onChange }} />;
    case "object":
      return <ObjectValue {...{ label, control, value, disabled, onChange }} />;
    case "number":
      return (
        <Draft
          id={id}
          label={id ? undefined : label}
          type="number"
          step={control.integer ? 1 : "any"}
          min={control.min}
          max={control.max}
          value={typeof value === "number" ? String(value) : ""}
          disabled={disabled}
          onCommit={(text) => {
            // An emptied field is no number: nothing to save (Reset gives the default back).
            if (text !== "" && Number(text) !== value) onChange(Number(text));
          }}
          className={cn(field, "w-24 text-right")}
        />
      );
    case "timezone":
      return (
        <TimeZonePicker
          id={id}
          label={label}
          value={typeof value === "string" ? value : ""}
          disabled={disabled}
          onChange={onChange}
        />
      );
    case "range": {
      const pair = Array.isArray(value) && value.length === 2 ? value : initial(schema);
      const [from, to] = pair as [number, number];
      const choice = {
        kind: "choice",
        options: control.options,
      } as const;
      return (
        <span className="flex items-center gap-3">
          <SchemaValue
            label={t("settings.from", { what: label })}
            schema={schema}
            control={choice}
            value={from}
            disabled={disabled}
            onChange={(next) => onChange([next, to])}
          />
          <span aria-hidden>–</span>
          <SchemaValue
            label={t("settings.to", { what: label })}
            schema={schema}
            control={choice}
            value={to}
            disabled={disabled}
            onChange={(next) => onChange([from, next])}
          />
        </span>
      );
    }
    case "chips":
      return (
        <Chips
          label={label}
          value={Array.isArray(value) ? value.map(String) : []}
          suggestions={control.suggestions}
          labels={control.labels}
          free={control.free ?? true}
          disabled={disabled}
          onChange={onChange}
        />
      );
    case "table":
      return (
        <Table
          label={label}
          control={control}
          value={Array.isArray(value) ? value : []}
          disabled={disabled}
          onChange={onChange}
        />
      );
    default:
      return null;
  }
}

/** At most this many known words are switches; more are chips with a searchable field. */
const FEW_WORDS = 12;

/** A list of words: one chip each with ×, and a field that adds one on Enter, offering the known words not yet in
 *  it. A short closed list of known words is a switch each instead. A stored word that is not known stays shown. */
function Chips({
  label,
  value,
  suggestions = [],
  labels = {},
  free,
  disabled,
  onChange,
}: {
  label: string;
  value: string[];
  suggestions?: string[];
  labels?: Record<string, string>;
  free: boolean;
  disabled: boolean;
  onChange: (value: string[]) => void;
}) {
  const add = (word: string) => {
    if (word && !value.includes(word)) onChange([...value, word]);
  };
  if (!free && suggestions.length > 0 && suggestions.length <= FEW_WORDS) {
    const choices = [...suggestions, ...value.filter((word) => !suggestions.includes(word))];
    return (
      <fieldset aria-label={label} className="m-0 flex min-w-0 flex-wrap gap-3 border-0 p-0">
        {choices.map((word) => (
          <label key={word} className="flex items-center gap-1.5 text-sm">
            <input
              type="checkbox"
              checked={value.includes(word)}
              disabled={disabled}
              onChange={(event) =>
                onChange(event.target.checked ? [...value, word] : value.filter((other) => other !== word))
              }
            />
            {suggestions.includes(word) ? (labels[word] ?? word) : t("settings.unlisted", { value: word })}
          </label>
        ))}
      </fieldset>
    );
  }
  const offered = suggestions
    .filter((word) => !value.includes(word))
    .map((word) => ({ value: word, label: labels[word] }));
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1.5">
      {value.map((word) => (
        <span
          key={word}
          className="flex min-w-0 items-center gap-1 rounded-full border border-border bg-muted py-0.5 pr-1 pl-2.5 text-sm"
        >
          <span className="truncate">{labels[word] ?? word}</span>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            disabled={disabled}
            onClick={() => onChange(value.filter((other) => other !== word))}
            aria-label={t("settings.removeItem", { item: word })}
            title={t("settings.removeItem", { item: word })}
            className="size-5 rounded-full"
          >
            <X aria-hidden className="size-3.5" />
          </Button>
        </span>
      ))}
      {suggestions.length > 0 ? (
        <Combobox
          label={t("settings.addTo", { what: label })}
          value=""
          options={offered}
          free={free}
          clearOnTake
          disabled={disabled}
          placeholder={t("settings.addItem")}
          onTake={add}
          className="w-36 max-sm:w-full"
        />
      ) : (
        <WordField label={label} disabled={disabled} onAdd={add} />
      )}
    </div>
  );
}

/** The field that adds a word to a list nobody knows the words of, on Enter or when it is left. */
function WordField({ label, disabled, onAdd }: { label: string; disabled: boolean; onAdd: (word: string) => void }) {
  const [text, setText] = useState("");
  const add = () => {
    onAdd(text.trim());
    setText("");
  };
  return (
    <input
      value={text}
      disabled={disabled}
      aria-label={t("settings.addTo", { what: label })}
      placeholder={t("settings.addItem")}
      onChange={(event) => setText(event.target.value)}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          add();
        }
      }}
      onBlur={add}
      className={cn(field, "w-36")}
    />
  );
}

/** What a row is called, for its remove button: its time zone's city, or its first value. */
function rowName(row: Record<string, unknown>, columns: [string, JsonSchema][]): string {
  const [key, schema] = columns[0] ?? ["", {}];
  const first = row[key];
  if (schema.format === "iana-timezone" && typeof first === "string") return cityOf(first);
  return first === undefined ? "" : String(first);
}

/** A list of tables: one row per item with a control per property, × to remove it, and Add for a new one. */
type DraftProps = {
  id?: string;
  label?: string;
  value: string;
  disabled: boolean;
  onCommit: (text: string) => void;
  className: string;
  type?: "text" | "number";
  step?: number | "any";
  min?: number;
  max?: number;
};

/** The select's value for "Other…": no listed name can be it. */
const OTHER = "\u0000other";

/** Listed names by their labels; with `free`, "Other…" opens a field for a name not listed (z348). */
function ValuesChoice({
  id,
  label,
  control,
  value,
  disabled,
  onChange,
}: Omit<Props, "schema" | "control"> & { control: Extract<Control, { kind: "values" }> }) {
  const current = value === undefined || value === null ? "" : String(value);
  const listed = current === "" || control.values.includes(current);
  const [other, setOther] = useState(!listed);
  useEffect(() => {
    if (!listed) setOther(true);
  }, [listed]);
  if (control.free && control.values.length > FEW_WORDS)
    return (
      <Combobox
        id={id}
        label={label}
        value={current}
        options={control.values.map((name) => ({ value: name, label: control.labels[name] }))}
        free
        disabled={disabled}
        placeholder={t("settings.notSet")}
        onTake={onChange}
        className="w-60 max-md:w-48 max-sm:w-full"
      />
    );
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-2 max-sm:w-full">
      <select
        id={id}
        aria-label={id ? undefined : label}
        value={other && control.free ? OTHER : current}
        disabled={disabled}
        onChange={(event) => {
          if (event.target.value === OTHER) {
            setOther(true);
            return;
          }
          setOther(false);
          onChange(event.target.value);
        }}
        className={cn(selectField, "max-sm:w-full")}
      >
        {current === "" && <option value="">{t("settings.notSet")}</option>}
        {!listed && !control.free && <option value={current}>{t("settings.unlisted", { value: current })}</option>}
        {control.values.map((name) => (
          <option key={name} value={name}>
            {control.labels[name] ?? name}
          </option>
        ))}
        {control.free && <option value={OTHER}>{t("settings.other")}</option>}
      </select>
      {other && control.free && (
        <Draft
          label={t("settings.otherName", { what: label })}
          value={listed ? "" : current}
          disabled={disabled}
          onCommit={(text) => text.trim() && onChange(text.trim())}
          className={cn(field, "w-48 max-sm:w-full")}
        />
      )}
    </span>
  );
}

/** A nested model: one control per property, indented on a wide screen and stacked on a phone; the whole object is
 *  handed back, so the row saves it as one inline table (z348). */
function ObjectValue({
  label,
  control,
  value,
  disabled,
  onChange,
}: Omit<Props, "schema" | "control" | "id"> & { control: Extract<Control, { kind: "object" }> }) {
  const object = value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
  const set = (key: string, next: unknown) => onChange({ ...object, [key]: next });
  return (
    <fieldset aria-label={label} className="space-y-2 border-l border-border pl-4 max-sm:pl-0 max-sm:border-l-0">
      {control.properties.map(([key, schema]) => {
        const name = unwrap(schema)?.title ?? key;
        const inner = controlFor(schema);
        const current = object[key];
        return (
          <div key={key} className="flex flex-wrap items-center gap-x-4 gap-y-1 max-sm:flex-col max-sm:items-stretch">
            <span className="min-w-32 text-sm">{name}</span>
            {inner.kind === "switch" ? (
              <input
                type="checkbox"
                aria-label={name}
                checked={current === true}
                disabled={disabled}
                onChange={(event) => set(key, event.target.checked)}
                className="size-4"
              />
            ) : inner.kind === "text" || inner.kind === "secret" ? (
              <Draft
                label={name}
                value={current === undefined || current === null ? "" : String(current)}
                disabled={disabled || inner.kind === "secret"}
                onCommit={(text) => set(key, text)}
                className={cn(field, "w-60 max-md:w-40 max-sm:w-full")}
              />
            ) : (
              <SchemaValue
                label={name}
                schema={schema}
                control={inner}
                value={current}
                disabled={disabled}
                onChange={(next) => set(key, next)}
              />
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

/** A field edited in place and saved when left or on Enter; it follows a value changed elsewhere. */
function Draft({ id, label, value, disabled, onCommit, className, type: kind = "text", step, min, max }: DraftProps) {
  const { text, type, saved, back } = useFieldText(value);
  return (
    <input
      id={id}
      aria-label={label}
      type={kind}
      step={step}
      min={min}
      max={max}
      value={text}
      disabled={disabled}
      onChange={(event) => type(event.target.value)}
      onBlur={() => {
        if (text === value) return;
        saved();
        onCommit(text);
      }}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
        if (event.key === "Escape") {
          event.stopPropagation();
          back();
        }
      }}
      className={className}
    />
  );
}

/** A list of tables: one row per item with a control per property, buttons to move or remove it, and Add. The order
 *  means something: in a list of time zones the first is yours ("Primary"). */
function Table({
  label,
  control,
  value,
  disabled,
  onChange,
}: {
  label: string;
  control: Extract<Control, { kind: "table" }>;
  value: unknown[];
  disabled: boolean;
  onChange: (value: unknown[]) => void;
}) {
  const rows = value.map((item) => asRow(item, control.item));
  const titles = (key: string, schema: JsonSchema) => schema.title ?? key;
  const [first, firstSchema] = control.columns[0] ?? ["", {}];
  const zones = firstSchema.format === TIMEZONE;
  const mine = ownZone();
  const missing = zones && !rows.some((row) => row[first] === mine);
  const fresh = () => initial({ ...control.item, default: undefined }) as Record<string, unknown>;
  const move = (from: number, to: number) => {
    const next = [...rows];
    const [moved] = next.splice(from, 1);
    if (moved) next.splice(to, 0, moved);
    onChange(next);
  };
  return (
    <div className="w-full">
      <ul className="flex flex-col gap-1.5">
        {rows.map((row, index) => {
          const name = rowName(row, control.columns) || String(index + 1);
          return (
            // A row's place is its identity (the order means something); its fields show what it holds now.
            // biome-ignore lint/suspicious/noArrayIndexKey: see above
            <li key={index} className="flex flex-wrap items-center gap-3 rounded-lg border border-border/70 p-1.5">
              {control.columns.map(([key, schema]) => {
                const inner = controlFor(schema);
                return (
                  <span key={key} className={cn("min-w-0", inner.kind === "timezone" && "flex-1 basis-56")}>
                    {inner.kind === "text" ? (
                      <Draft
                        label={`${titles(key, schema)} (${name})`}
                        value={row[key] === undefined ? "" : String(row[key])}
                        disabled={disabled}
                        onCommit={(text) =>
                          onChange(
                            rows.map((other, at) =>
                              at === index
                                ? {
                                    ...other,
                                    [key]: text,
                                  }
                                : other,
                            ),
                          )
                        }
                        className={cn(field, "w-40")}
                      />
                    ) : (
                      <SchemaValue
                        label={`${titles(key, schema)} (${name})`}
                        schema={schema}
                        control={inner}
                        value={row[key] ?? initial(schema)}
                        disabled={disabled}
                        onChange={(next) =>
                          onChange(
                            rows.map((other, at) =>
                              at === index
                                ? {
                                    ...other,
                                    [key]: next,
                                  }
                                : other,
                            ),
                          )
                        }
                      />
                    )}
                  </span>
                );
              })}
              {zones && (
                // Every row keeps the badge's column, so the first row's pickers are as wide as the others'.
                <span className="flex w-20 shrink-0 justify-center">
                  {index === 0 && (
                    <span className="rounded-md border border-primary/40 px-2 py-0.5 text-[11px] text-primary">
                      {t("settings.primary")}
                    </span>
                  )}
                </span>
              )}
              <span className="ml-auto flex items-center">
                <PaneAction
                  ghost
                  icon={ArrowUp}
                  disabled={disabled || index === 0}
                  onClick={() => move(index, index - 1)}
                >
                  {t("settings.moveUp", { item: name })}
                </PaneAction>
                <PaneAction
                  ghost
                  icon={ArrowDown}
                  disabled={disabled || index === rows.length - 1}
                  onClick={() => move(index, index + 1)}
                >
                  {t("settings.moveDown", { item: name })}
                </PaneAction>
                <PaneAction
                  ghost
                  icon={X}
                  disabled={disabled}
                  onClick={() => onChange(rows.filter((_, at) => at !== index))}
                >
                  {t("settings.removeItem", { item: name })}
                </PaneAction>
              </span>
            </li>
          );
        })}
      </ul>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button
          variant="outline"
          size="sm"
          disabled={disabled}
          onClick={() => onChange([...rows, fresh()])}
          aria-label={t("settings.addTo", { what: label })}
        >
          <Plus aria-hidden />
          {t("settings.add")}
        </Button>
        {missing && (
          <Button
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={() => onChange([{ ...fresh(), [first]: mine }, ...rows])}
          >
            <MapPin aria-hidden />
            {t("settings.useMyZone", { zone: cityOf(mine) })}
          </Button>
        )}
      </div>
    </div>
  );
}

type InstalledProps = Props & {
  control: Extract<Control, { kind: "installed" }>;
};
type InstalledOption = { value: string; label: string };

function AdapterChoices(props: InstalledProps) {
  const query = useCapabilities();
  const serves = (query.data?.adapters ?? []).filter((adapter) => adapter.capability === props.control.capability);
  // By the name of its plugin, as everywhere else; what hz brings itself, or a second one of a plugin, by its own.
  const options = serves.map(({ adapter, distribution }) => {
    const only = serves.filter((other) => other.distribution === distribution).length === 1;
    return { value: adapter, label: displayName(only && distribution !== "heinzel" ? distribution : adapter) };
  });
  const named = (adapter: string) => options.find(({ value }) => value === adapter)?.label ?? adapter;
  // Several on at once (ADR 0161) need no "None": switching every one off is none.
  if (props.control.none !== undefined && !props.control.multiple) {
    options.unshift({ value: props.control.none, label: "None" });
  }
  // Nothing configured, yet an adapter may serve it: hz binds the only one that need not be chosen by itself
  // (ADR 0055). Others may be installed too, and a core default says so on its own.
  const capability = query.data?.capabilities?.find((found) => found.name === props.control.capability);
  const serving = capability?.how === "automatic" ? capability.bound : null;
  const selected = Array.isArray(props.value) ? props.value.map(String) : [];
  // Connectors that are on and open links on the same host: such links are refused (ADR 0161), as doctor says.
  const owners = new Map<string, string[]>();
  for (const adapter of query.data?.adapters ?? []) {
    if (adapter.capability !== props.control.capability || !selected.includes(adapter.adapter)) continue;
    for (const host of adapter.links ?? []) owners.set(host, [...(owners.get(host) ?? []), adapter.adapter]);
  }
  const overlaps = [...owners].filter(([, names]) => names.length > 1);
  return (
    <InstalledChoices
      {...props}
      options={options}
      pending={!query.data}
      error={query.error?.message}
      unset={serving ? t("settings.onlyInstalled", { adapter: shortName(named(serving)) }) : undefined}
      unsetTitle={serving ? t("settings.onlyInstalled", { adapter: named(serving) }) : undefined}
      // With several on, the first is where a new document goes: say which, so the order is no secret.
      note={
        props.control.multiple && selected.length > 1
          ? t("settings.severalOn", { adapter: named(selected[0] ?? "") })
          : undefined
      }
      warning={props.control.multiple && overlaps.length > 0 ? t("settings.linkOverlap") : undefined}
      warningDetail={overlaps.map(([host, names]) => `${host}: ${names.map(named).join(", ")}`).join("; ")}
    />
  );
}

function ModuleChoices(props: InstalledProps) {
  const query = useInfo();
  const options = (query.data?.modules ?? []).map((module) => ({
    value: module.qualname,
    label: module.qualname,
  }));
  return <InstalledChoices {...props} options={options} pending={!query.data} error={query.error?.message} />;
}

/** The copy around an adapter's name leaves it this many characters within the pane's 60. */
const ADAPTER_NAME_LIMIT = 17;

/** A long adapter name cut short with an ellipsis; the full copy is the control's tooltip. */
function shortName(name: string): string {
  return name.length > ADAPTER_NAME_LIMIT ? `${name.slice(0, ADAPTER_NAME_LIMIT - 1)}…` : name;
}

/** Keep saved choices visible when their provider is absent; fetching options must never replace a value. */
function InstalledChoices({
  id,
  label,
  schema,
  control,
  value,
  disabled,
  onChange,
  options,
  pending,
  error,
  unset,
  unsetTitle,
  note,
  warning,
  warningDetail,
}: InstalledProps & {
  options: InstalledOption[];
  pending: boolean;
  error?: string;
  /** What the empty choice says instead of "not set": which adapter serves it while nothing is configured. */
  unset?: string;
  /** The whole of `unset` when it was cut short, as a tooltip. */
  unsetTitle?: string;
  /** A line under the choices, e.g. which of several is the default. */
  note?: string;
  /** A problem with the choices as they are, e.g. two connectors that are on claim the same link host. */
  warning?: string;
  /** What `warning` is about, e.g. each shared host and its connectors, on a line of its own. */
  warningDetail?: string;
}) {
  const saved = Array.isArray(value) ? value.map(String) : value == null ? [] : [String(value)];
  // A list of switches has no "None": a saved `none` is every switch off.
  // Each one once: a list that names one twice (a stale or hand-written save) is neither shown nor saved twice.
  const selected = control.multiple ? [...new Set(saved)].filter((item) => item !== control.none) : saved;
  const available = new Set(options.map((option) => option.value));
  const choices = [
    ...options,
    // While the choices load, a saved value is not known to be missing: show it plainly, never "(unavailable)".
    ...selected
      .filter((item) => !available.has(item))
      .map((item) => ({
        value: item,
        label: pending ? item : `${item} (unavailable)`,
      })),
  ];
  const labels = unwrap(schema)?.["x-labels"];
  return (
    <div className="min-w-0">
      {control.multiple ? (
        <fieldset aria-label={label} className="m-0 flex min-w-0 flex-wrap gap-3 border-0 p-0">
          {choices.map((option) => (
            <label key={option.value} className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                checked={selected.includes(option.value)}
                disabled={disabled || pending}
                onChange={(event) =>
                  onChange(
                    event.target.checked
                      ? [...selected, option.value]
                      : selected.filter((item) => item !== option.value),
                  )
                }
              />
              {labels?.[option.value] ?? option.label}
            </label>
          ))}
        </fieldset>
      ) : (
        <select
          id={id}
          aria-label={id ? undefined : label}
          value={selected[0] ?? ""}
          disabled={disabled || pending}
          onChange={(event) => onChange(event.target.value)}
          title={selected.length === 0 ? unsetTitle : undefined}
          className={selectField}
        >
          {selected.length === 0 && (
            <option value="" disabled>
              {unset ?? t("settings.notSet")}
            </option>
          )}
          {choices.map((option) => (
            <option key={option.value} value={option.value}>
              {labels?.[option.value] ?? option.label}
            </option>
          ))}
        </select>
      )}
      {control.multiple && selected.length === 0 && unset && !pending && (
        <p className="text-xs text-muted-foreground" title={unsetTitle}>
          {unset}
        </p>
      )}
      {note && !pending && <p className="text-xs text-muted-foreground">{note}</p>}
      {warning && !pending && (
        <div className="text-xs text-warn">
          <p>{warning}</p>
          {warningDetail && <p className="wrap-anywhere">{warningDetail}</p>}
        </div>
      )}
      {error && (
        <p role="alert" className="text-xs text-bad">
          {error}
        </p>
      )}
      {pending && !error && (
        <p role="status" className="text-xs text-muted-foreground">
          Loading choices…
        </p>
      )}
    </div>
  );
}

// The custom duration format uses kernel/_duration.py's DURATION_PATTERN. Keep its integer text and unit;
// final validation (including timedelta overflow) belongs to the setting's server-side validator.
const durationPattern = /^([1-9][0-9]*)([smhd])$/;
const durationUnits = {
  s: "seconds",
  m: "minutes",
  h: "hours",
  d: "days",
} as const;

function DurationValue({ id, label, value, disabled, onChange }: Omit<Props, "schema">) {
  const parts = typeof value === "string" ? durationPattern.exec(value) : null;
  const [amount, setAmount] = useState(parts?.[1] ?? "");
  const [unit, setUnit] = useState(parts?.[2] ?? "m");
  const [invalid, setInvalid] = useState(false);
  const errorId = useId();
  useEffect(() => {
    setAmount(parts?.[1] ?? "");
    setUnit(parts?.[2] ?? "m");
    setInvalid(false);
  }, [parts?.[1], parts?.[2]]);
  const commit = (nextUnit = unit) => {
    const next = `${amount}${nextUnit}`;
    const valid = durationPattern.test(next);
    setInvalid(!valid);
    if (valid && next !== value) onChange(next);
  };
  return (
    <div>
      <span className="flex items-center gap-1">
        <input
          id={id}
          aria-label={`${label} amount`}
          aria-invalid={invalid}
          aria-describedby={invalid ? errorId : undefined}
          value={amount}
          inputMode="numeric"
          pattern="[1-9][0-9]*"
          disabled={disabled}
          onChange={(event) => setAmount(event.target.value)}
          onBlur={() => commit()}
          onKeyDown={(event) => {
            if (event.key === "Enter") event.currentTarget.blur();
            if (event.key === "Escape") {
              event.stopPropagation();
              setAmount(parts?.[1] ?? "");
              setInvalid(false);
            }
          }}
          className={cn(field, "w-20 text-right")}
        />
        <select
          aria-label={`${label} unit`}
          value={unit}
          disabled={disabled}
          onChange={(event) => {
            setUnit(event.target.value);
            commit(event.target.value);
          }}
          className={selectField}
        >
          {Object.entries(durationUnits).map(([key, title]) => (
            <option key={key} value={key}>
              {title}
            </option>
          ))}
        </select>
      </span>
      {invalid && (
        <p id={errorId} role="alert" className="text-xs text-bad">
          Enter a positive whole number.
        </p>
      )}
    </div>
  );
}
