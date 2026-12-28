// All topics: what they are called, who follows them and when something was said there last.
import { useNavigate } from "react-router";
import { Empty, Loaded } from "@/components/common";
import { NavRow } from "@/components/ui/nav-row";
import { namesOf } from "@/crew/words";
import { when } from "@/heinzel/page/when";
import { t } from "@/i18n";
import { type Topic, useTopics } from "./queries";

export const topicAt = (topic: string) => `/heinzel/topic/${encodeURIComponent(topic)}`;

export function followersOf({ followers, you_follow }: Topic): string {
  const names = [...(you_follow ? [t("crew.you")] : []), ...followers.map(({ name }) => name)];
  if (names.length === 0) return t("topics.nobody");
  return t(names.length === 1 && !you_follow ? "topics.follows1" : "topics.follow", { names: namesOf(names) });
}

export function Topics() {
  const navigate = useNavigate();
  const query = useTopics();
  return (
    <Loaded query={query}>
      {({ topics }) =>
        topics.length === 0 ? (
          <Empty text={t("topics.none")} gnome={{}} />
        ) : (
          <ul aria-label={t("topics.title")} className="divide-y divide-border">
            {topics.map((one) => (
              <li key={one.topic}>
                <NavRow
                  onClick={() => navigate(topicAt(one.topic))}
                  className="h-auto flex-col items-start gap-0.5 px-3 py-2.5 text-left"
                >
                  <span className="w-full break-words font-medium">#{one.topic}</span>
                  <span className="w-full break-words text-sm">{followersOf(one)}</span>
                  <span className="w-full text-xs text-muted-foreground">
                    {[
                      t(one.messages === 1 ? "topics.messages1" : "topics.messages", { count: one.messages }),
                      one.notes > 0 && t(one.notes === 1 ? "notes.count1" : "notes.count", { count: one.notes }),
                      when(one.last),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </NavRow>
              </li>
            ))}
          </ul>
        )
      }
    </Loaded>
  );
}
