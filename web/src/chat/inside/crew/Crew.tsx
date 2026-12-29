// The tab "Crew" of a Heinzel: who it talks with, which topics it follows, and where it writes itself.
import { Plus } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { useNavigate } from "react-router";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { namesOf } from "@/crew/words";
import { when } from "@/heinzel/page/when";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { useFollow } from "@/topics/queries";
import { topicAt } from "@/topics/Topics";
import { Block, NotYet } from "../Block";
import type { PartProps } from "../parts";
import { useUnsaved } from "../unsaved";
import { nameOn, type TopicsOf, useTopicsOf } from "./net";
import { Talks } from "./Talks";

const FEW = 5;

function Piece({ last }: Readonly<{ last: TopicsOf["follows"][number]["last"] }>) {
  if (!last) return null;
  return (
    <span className="line-clamp-2 w-full break-words text-sm">
      {last.by ? nameOn(last.by) : t("crew.you")}: {last.text || t("crew.lost")}
    </span>
  );
}

function TopicRow({
  topic,
  note,
  onOpen,
  children,
  end,
}: Readonly<{ topic: string; note: string; onOpen: () => void; children?: ReactNode; end?: ReactNode }>) {
  return (
    <li className="flex flex-wrap items-center gap-x-1">
      <NavRow
        onClick={onOpen}
        className="-mx-2 h-auto min-w-0 flex-1 basis-48 flex-col items-start gap-0.5 py-1.5 text-left"
      >
        <span className="w-full break-words font-medium">#{topic}</span>
        {children}
        <span className="w-full break-words text-xs text-muted-foreground">{note}</span>
      </NavRow>
      {end}
    </li>
  );
}

function Stop({ topic, sessionId }: Readonly<{ topic: string; sessionId: string }>) {
  const follow = useFollow(topic);
  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        data-pane-action
        disabled={follow.isPending}
        aria-label={t("insideCrew.stopIt", { topic })}
        onClick={() => follow.mutate({ session_id: sessionId, stop: true })}
      >
        {t("insideCrew.stop")}
      </Button>
      {follow.isError && (
        <p role="alert" className="w-full text-sm">
          {t("notes.failed", { reason: reasonOf(follow.error) })}
        </p>
      )}
    </>
  );
}

function FollowOne({ sessionId }: Readonly<{ sessionId: string }>) {
  const [words, setWords] = useState("");
  useUnsaved(words.trim() !== "");
  const topic = words.trim().replace(/^#+/, "");
  const follow = useFollow(topic);
  const id = useId();
  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (topic && !follow.isPending) follow.mutate({ session_id: sessionId }, { onSuccess: () => setWords("") });
      }}
    >
      <label htmlFor={id} className="sr-only">
        {t("insideCrew.followField")}
      </label>
      <input
        id={id}
        value={words}
        placeholder={t("insideCrew.followField")}
        onChange={(event) => setWords(event.target.value)}
        className="h-9 min-w-0 flex-1 basis-32 rounded-lg border border-border bg-input px-3 text-ui pointer-coarse:h-11"
      />
      <Button type="submit" data-pane-action disabled={!topic || follow.isPending} className="shrink-0">
        <Plus aria-hidden />
        {t("insideCrew.follow")}
      </Button>
      {follow.isError && (
        <p role="alert" className="w-full text-sm">
          {t("notes.failed", { reason: reasonOf(follow.error) })}
        </p>
      )}
    </form>
  );
}

export default function Crew({ sessionId, name, size: given, newest, retired, leave, toAll }: Readonly<PartProps>) {
  // The picture of who talks with whom needs room: all of it makes the view large, or unfolds where that can't be.
  const [unfolded, setUnfolded] = useState(false);
  const size = unfolded ? "page" : given;
  const navigate = useNavigate();
  const read = useTopicsOf(sessionId);
  const few = <T,>(all: T[]) => (size === "beside" ? all.slice(0, FEW) : all);
  const open = (topic: string) => leave(() => navigate(topicAt(topic)));
  const topics = read.data;
  return (
    <>
      <p className="border-b border-border px-4 py-3 text-sm text-muted-foreground">
        {t("insideCrew.means", { name })}
      </p>
      <Talks
        heinzel={{ sessionId, name }}
        size={size}
        newest={newest}
        toAll={size === "page" ? null : (toAll ?? (() => setUnfolded(true)))}
      />
      {!read.missing && (
        <>
          <Block title={t("insideCrew.follows")}>
            {!topics ? (
              <NotYet read={read} failed={t("insideCrew.failed")} />
            ) : topics.follows.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("insideCrew.followsNone", { name })}</p>
            ) : (
              <ul>
                {few(topics.follows).map(({ topic, since, at_once: atOnce, alert, last }) => {
                  const began = when(since);
                  return (
                    <TopicRow
                      key={topic}
                      topic={topic}
                      onOpen={open(topic)}
                      note={[
                        began && t("insideCrew.since", { when: began }),
                        t(alert ? "insideCrew.alerts" : atOnce ? "insideCrew.atOnce" : "insideCrew.collected"),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                      end={!retired && <Stop topic={topic} sessionId={sessionId} />}
                    >
                      <Piece last={last} />
                    </TopicRow>
                  );
                })}
              </ul>
            )}
            {topics && !retired && <FollowOne sessionId={sessionId} />}
          </Block>
          {topics && (
            <Block title={t("insideCrew.writes")}>
              {topics.writes.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("insideCrew.writesNone", { name })}</p>
              ) : (
                <ul>
                  {few(topics.writes).map(({ topic, times, last, followers }) => {
                    const at = when(last?.at);
                    const names = followers.map(nameOn);
                    return (
                      <TopicRow
                        key={topic}
                        topic={topic}
                        onOpen={open(topic)}
                        note={[
                          t(times === 1 ? "insideCrew.messages1" : "insideCrew.messages", { count: times }),
                          at && t("insideCrew.last", { when: at }),
                          names.length === 0
                            ? t("topics.nobody")
                            : t(names.length === 1 ? "topics.follows1" : "topics.follow", { names: namesOf(names) }),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      >
                        <Piece last={last} />
                      </TopicRow>
                    );
                  })}
                </ul>
              )}
              <Button
                type="button"
                variant="ghost"
                size="sm"
                data-pane-action
                onClick={leave(() => navigate("/heinzel/topics"))}
                className="-ml-2 self-start"
              >
                {t("insideCrew.write")}
              </Button>
            </Block>
          )}
        </>
      )}
    </>
  );
}
