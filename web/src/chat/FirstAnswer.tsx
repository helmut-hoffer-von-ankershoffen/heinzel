// The answer a mail got before the one on this card, from any Heinzel: a second one is sent knowing the first.
import type { SchemaChatAction } from "@/api/client";
import { when } from "@/heinzel/page/when";
import { t } from "@/i18n";

export function FirstAnswer({ before }: { before: SchemaChatAction["before"] }) {
  if (!before) return null;
  const day = when(before.at) ?? "";
  return (
    <div>
      <p className="font-medium text-warn">
        {before.sure
          ? t(before.text ? "letter.before" : "letter.beforeGone", { when: day })
          : t(before.text ? "letter.beforeUnsure" : "letter.beforeUnsureGone", { when: day })}
      </p>
      {before.text && (
        <blockquote className="mt-1 max-h-40 overflow-y-auto border-l-2 pl-3 whitespace-pre-wrap [overflow-wrap:anywhere]">
          {before.text}
        </blockquote>
      )}
    </div>
  );
}
