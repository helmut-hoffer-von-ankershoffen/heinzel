// One topic: what was said in it back to the first day, who follows it, and a field for the person's own words.
import { ArrowLeft, NotebookPen, Send } from "lucide-react";
import { useDeferredValue, useId, useLayoutEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { useHeinzelSessions } from "@/api/queries";
import { Loaded, Page } from "@/components/common";
import { Button } from "@/components/ui/button";
import { MoreLine } from "@/components/ui/nav-row";
import { SearchField } from "@/components/ui/search-field";
import { Switch } from "@/components/ui/switch";
import type { Known } from "@/crew/CrewTalk";
import { Said } from "@/crew/Said";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { canShowMore, STEP, type Topic, useFollow, useTopic, useTopics, useWrite } from "./queries";
import { followersOf } from "./Topics";

const LONGEST = 1000;

/** Who hears it: the person, and each Heinzel of this computer; those elsewhere are only named. */
function Followers({ topic, about, known }: Readonly<{ topic: string; about?: Topic; known: Known }>) {
  const [open, setOpen] = useState(false);
  const follow = useFollow(topic);
  const id = useId();
  const followers = new Map((about?.followers ?? []).filter((one) => !one.workspace).map((one) => [one.heinzel, one]));
  const elsewhere = (about?.followers ?? []).filter((one) => one.workspace);
  const heinzels = [...known.values()].filter(({ state }) => state !== "retired");
  const you = about?.you_follow ?? false;
  return (
    <section aria-label={t("topics.followers")}>
      <MoreLine open={open} onClick={() => setOpen(!open)} className="flex w-full gap-1.5 text-left text-sm">
        <span className="min-w-0 truncate">{about ? followersOf(about) : t("topics.nobody")}</span>
      </MoreLine>
      {open && (
        <ul className="divide-y divide-border">
          <li className="flex items-center gap-3 py-2">
            <div className="min-w-0 flex-1 text-sm">
              <p id={`${id}-you`}>{t("crew.you")}</p>
              <p className="text-xs text-muted-foreground">{t("topics.youHear")}</p>
            </div>
            <Switch
              labelledBy={`${id}-you`}
              on={you}
              disabled={follow.isPending}
              onToggle={() => follow.mutate({ stop: you })}
            />
          </li>
          {heinzels.map(({ session_id, name }) => {
            const one = followers.get(session_id);
            return (
              <li key={session_id} className="flex items-center gap-3 py-2">
                <div className="min-w-0 flex-1 text-sm">
                  <p id={`${id}-${session_id}`} className="break-words">
                    {name}
                  </p>
                  {one && (
                    <label className="flex items-center gap-2 text-xs text-muted-foreground pointer-coarse:min-h-11">
                      <input
                        type="checkbox"
                        checked={one.at_once === true}
                        disabled={follow.isPending}
                        onChange={() => follow.mutate({ session_id, at_once: one.at_once !== true })}
                        className="size-4 shrink-0 accent-primary"
                      />
                      {t("topics.atOnce")}
                    </label>
                  )}
                </div>
                <Switch
                  labelledBy={`${id}-${session_id}`}
                  on={!!one}
                  disabled={follow.isPending}
                  onToggle={() => follow.mutate({ session_id, stop: !!one })}
                />
              </li>
            );
          })}
          {elsewhere.map((one) => (
            <li key={`${one.workspace}/${one.heinzel}`} className="py-2 text-sm">
              {t("crew.nameOn", { name: one.name, place: one.workspace_name || t("crew.elsewhere") })}
            </li>
          ))}
        </ul>
      )}
      {follow.isError && (
        <p role="alert" className="text-sm">
          {t("notes.failed", { reason: reasonOf(follow.error) })}
        </p>
      )}
    </section>
  );
}

function Write({ topic }: Readonly<{ topic: string }>) {
  const [text, setText] = useState("");
  // The same press twice, or once more after a lost answer, is one message; other words are another one.
  const request = useRef<{ id: string; text: string } | null>(null);
  const write = useWrite(topic);
  const id = useId();
  const send = () => {
    const said = text.trim();
    if (!said || write.isPending) return;
    if (request.current?.text !== said) request.current = { id: crypto.randomUUID(), text: said };
    write.mutate(
      { text: said, request_id: request.current.id },
      {
        onSuccess: () => {
          request.current = null;
          setText("");
        },
      },
    );
  };
  return (
    <form
      className="flex flex-col gap-1.5"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <label htmlFor={id} className="sr-only">
        {t("topics.write", { topic })}
      </label>
      <div className="flex items-end gap-2">
        <textarea
          id={id}
          value={text}
          maxLength={LONGEST}
          rows={1}
          placeholder={t("topics.write", { topic })}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            send();
          }}
          className="field-sizing-content max-h-40 min-h-9 min-w-0 flex-1 resize-none rounded-lg border border-border bg-input px-3 py-1.5 text-ui pointer-coarse:min-h-11 pointer-coarse:py-2.5"
        />
        <Button type="submit" data-pane-action disabled={!text.trim() || write.isPending} className="shrink-0">
          <Send aria-hidden />
          {t("topics.send")}
        </Button>
      </div>
      {write.isError && (
        <p role="alert" className="text-sm">
          {t("notes.failed", { reason: reasonOf(write.error) })}
        </p>
      )}
    </form>
  );
}

function Talk({ topic, about, known }: Readonly<{ topic: string; about?: Topic; known: Known }>) {
  const navigate = useNavigate();
  const [words, setWords] = useState("");
  const [limit, setLimit] = useState(STEP);
  const query = useTopic(topic, useDeferredValue(words.trim()), limit);
  const end = useRef<HTMLDivElement>(null);
  const newest = query.data?.messages.at(-1)?.message_id;
  // The newest stands at the end, beside the field: that is where one reads on when something comes.
  useLayoutEffect(() => {
    if (newest) end.current?.scrollIntoView({ block: "nearest" });
  }, [newest]);
  return (
    <div className="flex flex-col gap-4">
      <Followers topic={topic} about={about} known={known} />
      <div className="flex items-center gap-2">
        <SearchField
          label={t("topics.search")}
          placeholder={t("topics.search")}
          value={words}
          onChange={(event) => setWords(event.target.value)}
          className="min-w-0 flex-1 pointer-coarse:min-h-11"
        />
        {!!about?.notes && (
          <Button
            type="button"
            variant="ghost"
            data-pane-action
            onClick={() => navigate(`/heinzel/notes?tag=${encodeURIComponent(topic)}`)}
            className="shrink-0"
          >
            <NotebookPen aria-hidden />
            {t(about.notes === 1 ? "notes.count1" : "notes.count", { count: about.notes })}
          </Button>
        )}
      </div>
      <Loaded query={query}>
        {({ messages, more, zone }) => (
          <section aria-label={t("topics.talk", { topic })} className="flex flex-col gap-1">
            {more && canShowMore(limit) && (
              <MoreLine open={false} onClick={() => setLimit(limit + STEP)}>
                {t("topics.older")}
              </MoreLine>
            )}
            {messages.length === 0 && (
              <p className="text-sm text-muted-foreground">{t(words.trim() ? "topics.noneFound" : "topics.empty")}</p>
            )}
            <Said messages={messages} zone={zone} known={known} />
          </section>
        )}
      </Loaded>
      <Write topic={topic} />
      <div ref={end} />
    </div>
  );
}

export function TopicPage() {
  const { topic = "" } = useParams();
  const navigate = useNavigate();
  const about = useTopics().data?.topics.find((one) => one.topic.toLocaleLowerCase() === topic.toLocaleLowerCase());
  const known: Known = new Map((useHeinzelSessions(true).data?.sessions ?? []).map((one) => [one.session_id, one]));
  return (
    <Page title={`#${topic}`}>
      <div className="-mt-6 flex flex-col gap-2">
        <Button
          type="button"
          variant="ghost"
          data-pane-action
          onClick={() => navigate("/heinzel/topics")}
          className="-ml-3 self-start text-muted-foreground"
        >
          <ArrowLeft aria-hidden />
          {t("topics.back")}
        </Button>
        <h2 className="break-words text-xl font-semibold">#{topic}</h2>
      </div>
      <Talk key={topic} topic={topic} about={about} known={known} />
    </Page>
  );
}
