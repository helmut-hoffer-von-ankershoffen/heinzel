// Its tags, below its name: the words it is found by, which it and its person put there. Each opens the notes that have it.
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { useMind } from "@/heinzel/mind";
import { useTagsNow } from "@/heinzel/news";
import { t } from "@/i18n";

export function Tags({ sessionId, name }: { sessionId: string; name: string }) {
  const navigate = useNavigate();
  const tags = useTagsNow(sessionId, useMind(sessionId).data);
  if (tags.length === 0) return null;
  return (
    <ul aria-label={t("page.tags", { name })} className="flex flex-wrap gap-1.5 pt-1">
      {tags.map((tag) => (
        <li key={tag} className="max-w-full">
          <Button
            type="button"
            size="sm"
            onClick={() => navigate(`/heinzel/notes?tag=${encodeURIComponent(tag)}`)}
            className="max-w-full rounded-full font-normal pointer-coarse:min-h-11"
          >
            <span className="truncate">#{tag}</span>
          </Button>
        </li>
      ))}
    </ul>
  );
}
