// A job may report one measured value against an explicit limit. Keep the report itself readable on every client.
import { t } from "@/i18n";

const number = String.raw`\d{1,6}(?:[.,]\d{1,2})?`;
const unit = "(°C|°F|%|GB|MB|ms)";
// Job notices flatten whitespace. A full stop or a line break separates the leading comparison from the report.
const endOfLead = String.raw`\.? *(?:\r?\n|$)|\. +`;
// Let the job name what it measured. Only the complete, labelled comparison at the start is a chart.
const label = String.raw`([\p{L}][\p{L} -]{0,22})`;
const target = "(Limit|Threshold|Target|Goal|Grenze|Grenzwert|Ziel)";
const header = new RegExp(`^${label} (${number}) *${unit} · ${target} (${number}) *${unit}(?:${endOfLead})`, "u");
const stale =
  /\b(?:yesterday|last|old|earlier|previous|missing|unavailable|no|offline|error|stale|invalid|gestern|früher|zuletzt|fehlt|kein|veraltet|fehler)\b/iu;

// Never infer freshness from arbitrary follow-up prose. Only draw a standalone comparison, a known status
// or a difference we can verify against both values. Otherwise the entire original notice remains readable.
const fanSpeed =
  /^(?:(?:The )?Fan (?:was |is )?at (?:\d{1,2}|100) ?%(?:, and the processor was running without throttling)?|(?:Der )?Lüfter (?:lief mit |bei )(?:\d{1,2}|100) ?%(?: Leistung)?)\.?$/iu;
const simpleStatus =
  /^(?:All clear|No (?:thermal )?throttling(?: detected)?|Alles in Ordnung|Keine Drosselung|Mehr dazu)\.?$/iu;
const difference = new RegExp(
  String.raw`^(?:The \p{L}+|Usage) is (${number}) *(°C|°F|GB|MB|ms|percentage points?) (above|below) (?:the )?(?:limit|threshold|target|goal)\.?$`,
  "iu",
);

function supportedDetail(body: string, value: number, limit: number, unit: string) {
  if (!body || simpleStatus.test(body) || fanSpeed.test(body)) return true;
  const [, amount, kind, direction] = difference.exec(body) ?? [];
  if (!amount || !kind || !direction) return false;
  const delta = Number(amount.replace(",", ".")) * (direction.toLowerCase() === "above" ? 1 : -1);
  return (unit === "%" ? /^percentage points?$/iu.test(kind) : kind === unit) && Math.abs(value - limit - delta) < 1e-8;
}

// The two older CPU notices state what was read at the time. Match their complete forms so a quote, missing
// reading or correction can never be turned into a measurement by picking numbers out of a longer story.
const processorReading = String.raw`(?:Your Mac[’']s processor is at|At \d\d:\d\d on [A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2} \d{4} the Mac[’']s processor reads)`;
const context = String.raw`(?:, at \d\d:\d\d on [A-Z][a-z]+, \d{1,2} [A-Z][a-z]+ \d{4}, just as it became busy)?`;
const fan = String.raw`(?: The fan is running at \d{1,3}%, and macOS is not slowing it down for heat\.| It is still busy; the fan runs at \d{1,3}%\.)?`;
const cpuNotice = new RegExp(
  `^${processorReading} (${number}) °C, above (?:the|your) (${number}) °C limit${context}\\.${fan}$`,
);

function comparison(label: string, value: string, limitLabel: string, threshold: string, unit: string, body: string) {
  const reading = Number(value.replace(",", "."));
  const limit = Number(threshold.replace(",", "."));
  const scale = unit === "%" ? 100 : Math.max(reading, limit);
  if (!scale || reading > scale || limit > scale) return null;
  return { label, value, reading, limitLabel, threshold, limit, unit, scale, body };
}

export function reportComparison(text: string) {
  const fields = header.exec(text);
  if (fields) {
    const [, label, value, unit, limitLabel, threshold, otherUnit] = fields;
    if (
      !label ||
      stale.test(label) ||
      label === limitLabel ||
      !value ||
      !unit ||
      !limitLabel ||
      !threshold ||
      unit !== otherUnit
    ) {
      return null;
    }
    const body = text.slice(fields[0].length);
    const result = comparison(label, value, limitLabel, threshold, unit, body);
    return result && supportedDetail(body.trim(), result.reading, result.limit, unit) ? result : null;
  }
  const [, value, threshold] = cpuNotice.exec(text.trim()) ?? [];
  if (!value || !threshold) return null;
  const result = comparison(t("jobs.reading.cpu"), value, t("jobs.reading.limit"), threshold, "°C", text);
  return result && result.reading > result.limit ? result : null;
}

/** Two bars share one zero baseline. Their visible labels and values also carry the comparison for a screen reader. */
export function ReportComparison({ data }: { data: NonNullable<ReturnType<typeof reportComparison>> }) {
  const rows = [
    { label: data.label, value: data.value, amount: data.reading, fill: "bg-primary" },
    { label: data.limitLabel, value: data.threshold, amount: data.limit, fill: "bg-muted-foreground" },
  ];
  return (
    <dl className="grid min-w-0 grid-cols-[fit-content(40%)_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 rounded-md bg-muted/50 px-3 py-2 text-xs">
      {rows.map(({ label, value, amount, fill }) => (
        <div className="contents" key={label}>
          <dt className="min-w-0 font-medium [overflow-wrap:anywhere]">{label}</dt>
          <dd className="col-span-2 grid grid-cols-subgrid items-center">
            <span aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-muted">
              <span
                className={`block h-full rounded-full ${fill}`}
                style={{ width: `${(100 * amount) / data.scale}%` }}
              />
            </span>
            <span className="text-right font-medium tabular-nums">
              {value} {data.unit}
            </span>
          </dd>
        </div>
      ))}
    </dl>
  );
}
