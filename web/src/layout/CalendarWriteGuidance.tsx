import { useEffect, useRef } from "react";
import { useCapabilities } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
import type { SettingsNav } from "./settingsSections";

/** Guidance only; consent remains on the connector's own page. */
export function CalendarWriteGuidance({
  connectors,
  onOpen,
}: {
  connectors: SettingsNav["connectors"];
  onOpen: (id: string) => void;
}) {
  const [params] = useSearchParams();
  const heading = useRef<HTMLHeadingElement>(null);
  const capabilities = useCapabilities();
  const requested = params.get("calendarIntent") === "write";
  const adapter = capabilities.data?.capabilities.find((entry) => entry.name === "calendar")?.bound;
  const provider = capabilities.data?.adapters.find(
    (entry) => entry.adapter === adapter && entry.capability === "calendar",
  );
  const matching = connectors.filter(
    (entry) =>
      provider?.modes?.includes("write") && entry.plugin.capabilities?.includes(`${provider.adapter}:calendar`),
  );
  const writers =
    capabilities.data?.adapters.filter((entry) => entry.capability === "calendar" && entry.modes?.includes("write")) ??
    [];
  const status = !provider
    ? "calendar.writeUnavailable"
    : provider.modes?.includes("write")
      ? "calendar.writeProvider"
      : provider.modes?.includes("read")
        ? "calendar.writeReadOnly"
        : "calendar.writeUnknown";
  useEffect(() => {
    if (requested) heading.current?.focus();
  }, [requested]);
  if (!requested) return null;
  return (
    <section
      aria-labelledby="calendar-write-guidance"
      className="mb-4 space-y-3 rounded-xl border border-border p-3 text-sm"
    >
      <h3 id="calendar-write-guidance" ref={heading} tabIndex={-1} className="font-medium">
        {t("calendar.writeTitle")}
      </h3>
      <p>{t(status, { provider: provider?.adapter ?? "" })}</p>
      {provider?.modes?.includes("write") ? (
        <p>{t("calendar.writePermissions")}</p>
      ) : (
        <p>
          {writers.length
            ? t("calendar.writeAlternatives", { providers: writers.map((entry) => entry.adapter).join(", ") })
            : t("calendar.writeUnsupported")}
        </p>
      )}
      <p>{t("calendar.writeHelp")}</p>
      {matching.map((entry) => (
        <Button key={entry.id} variant="outline" onClick={() => onOpen(entry.id)}>
          {t("calendar.openConnector", { title: entry.title })}
        </Button>
      ))}
    </section>
  );
}
