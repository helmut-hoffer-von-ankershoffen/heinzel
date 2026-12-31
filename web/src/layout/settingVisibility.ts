import type { SchemaSettingInfo } from "@/api/client";
import type { PendingSetting } from "./pendingSettings";
import { type JsonSchema, unwrap } from "./settingSchema";

const SIBLING_KEY = /^[A-Za-z0-9_-]+$/;
const UNSAFE_KEYS = new Set(["__proto__", "constructor", "prototype"]);
const SCALAR_TYPES = new Set(["string", "boolean", "integer", "number", "null"]);

function scalar(value: unknown): boolean {
  return (
    value === null ||
    typeof value === "string" ||
    typeof value === "boolean" ||
    (typeof value === "number" && Number.isFinite(value))
  );
}

function condition(raw: unknown) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return;
  const { key, values } = raw as { key?: unknown; values?: unknown };
  if (
    typeof key !== "string" ||
    !SIBLING_KEY.test(key) ||
    UNSAFE_KEYS.has(key) ||
    !Array.isArray(values) ||
    values.length === 0 ||
    !values.every(scalar)
  )
    return;
  return { key, values: values as unknown[] };
}

/** A display rule only. A bad rule leaves the ordinary setting visible. */
export function settingVisibility(
  settings: readonly SchemaSettingInfo[],
  changes: readonly PendingSetting[],
  expert: boolean,
): (row: SchemaSettingInfo) => boolean {
  const fullName = ({ section, key }: SchemaSettingInfo) => `${section}.${key}`;
  const byName = new Map(settings.map((row) => [fullName(row), row]));
  const pending = new Map(changes.map((change) => [change.key, change]));

  return (row) => {
    const rule = condition(row.json_schema?.["x-when"]);
    if (!rule || rule.key === row.key) return true;
    const controller = byName.get(`${row.section}.${rule.key}`);
    if (!controller || controller.section !== row.section || controller.key !== rule.key) return true;
    const raw = controller.json_schema as JsonSchema | null | undefined;
    const schema = unwrap(raw ?? undefined);
    // Compare plain values only. Secret and conditional controllers can disclose state or make each other unreachable.
    if (
      !schema ||
      schema.writeOnly ||
      schema.format === "password" ||
      schema.deprecated ||
      raw?.["x-when"] !== undefined ||
      typeof schema.type !== "string" ||
      !SCALAR_TYPES.has(schema.type)
    )
      return true;

    const change = pending.get(fullName(controller));
    const value =
      controller.source !== "env" && change?.expected && change.over === JSON.stringify(controller.value ?? null)
        ? change.expected.value
        : controller.value;
    if (!scalar(value) || rule.values.includes(value)) return true;
    return expert && (row.source !== "default" || pending.has(fullName(row)));
  };
}
