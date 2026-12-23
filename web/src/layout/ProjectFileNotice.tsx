// One line at the top of Settings for settings a project's hz.toml holds though a project can't set them: after the
// update that took this away, or when somebody adds one. Said until the person closes it, and again only for others.
import { X } from "lucide-react";
import { useState } from "react";
import type { SchemaConfigReport } from "@/api/client";
import { PaneAction } from "@/components/PaneActions";
import { t } from "@/i18n";

const READ = "hz.projectFileNotice";
const names = new Intl.ListFormat("en");

function lastRead(): string | null {
  try {
    return localStorage.getItem(READ);
  } catch {
    return null;
  }
}

export function ProjectFileNotice({ report }: Readonly<{ report: SchemaConfigReport }>) {
  const file = report.files.find((entry) => entry.scope === "project")?.path;
  const ignored = report.ignored_in_project ?? [];
  const what = `${file} ${ignored.join(" ")}`;
  const [read, setRead] = useState(lastRead);
  if (!file || ignored.length === 0 || read === what) return null;
  const close = () => {
    setRead(what);
    try {
      localStorage.setItem(READ, what);
    } catch {
      // Storage blocked: it is said again the next time Settings opens.
    }
  };
  return (
    <section
      aria-label={t("settings.projectFile.title")}
      className="flex shrink-0 items-start gap-2 border-b border-border py-2 pr-2 pl-5 text-sm max-sm:pl-4"
    >
      <p className="min-w-0 flex-1 break-words">
        {t("settings.projectFile.body", { file, names: names.format(ignored) })}
      </p>
      <PaneAction ghost icon={X} onClick={close}>
        {t("settings.projectFile.close")}
      </PaneAction>
    </section>
  );
}
