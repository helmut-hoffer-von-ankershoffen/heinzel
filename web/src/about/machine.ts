// The workspace computer's facts in words, in the order and format the Mac and iPhone screen uses.
import type { components } from "@/api/schema";
import { t } from "@/i18n";

export type Machine = components["schemas"]["WorkspaceMachine"];

/** Decimal gigabytes: one decimal below 10, none above. */
export function gigabytes(bytes: number): string {
  const value = bytes / 1e9;
  return value < 9.95 ? value.toFixed(1) : value.toFixed(0);
}

const free = (left: number | null | undefined, total: number | null | undefined) =>
  left != null && total != null ? t("about.freeOf", { free: gigabytes(left), total: gigabytes(total) }) : null;

export function operatingSystem(machine: Machine): string | null {
  if (!machine.os_name) return null;
  const build = machine.os_build ? ` (${machine.os_build})` : "";
  return `${[machine.os_name, machine.os_version].filter(Boolean).join(" ")}${build}`;
}

/** Each fact as a labelled row; one the server could not read says so. */
export function machineRows(machine: Machine): [label: string, value: string][] {
  const cores = machine.cpu_cores != null ? t("about.cores", { count: machine.cpu_cores }) : null;
  const rows: [string, string | null][] = [
    [t("about.directory"), machine.install_dir ?? null],
    [t("about.operatingSystem"), operatingSystem(machine)],
    [t("about.processor"), [machine.architecture, cores].filter(Boolean).join(" · ") || null],
    [t("about.memory"), free(machine.memory_available, machine.memory_total)],
    [t("about.disk"), free(machine.disk_free, machine.disk_total)],
    [t("about.load"), machine.load_1m != null ? machine.load_1m.toFixed(1) : null],
  ];
  return rows.map(([label, value]) => [label, value ?? t("about.notAvailable")]);
}
