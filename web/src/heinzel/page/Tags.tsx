// Its tags, below its name: the words it is found by, which it and its person put there. Each opens all that has it.
import { Link } from "react-router";
import { useMind } from "@/heinzel/mind";
import { t } from "@/i18n";

export function Tags({ sessionId, name }: { sessionId: string; name: string }) {
  const tags = useMind(sessionId).data?.row.tags ?? [];
  if (tags.length === 0) return null;
  return (
    <ul aria-label={t("page.tags", { name })} className="-mx-1 flex flex-wrap items-center text-sm">
      {tags.map((tag) => (
        <li key={tag} className="max-w-full">
          <Link
            to={`/heinzel/notes?tag=${encodeURIComponent(tag)}`}
            className="flex min-h-9 max-w-full items-center rounded px-1 underline-offset-4 hover:underline pointer-coarse:min-h-11"
          >
            <span className="truncate">#{tag}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
