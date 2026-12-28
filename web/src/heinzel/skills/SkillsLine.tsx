// "Nele can use 7 skills and wrote 3 of them": the line of a Heinzel's skills in "Inside NAME" (ADR 0237). It is always
// there, and while hz has not answered it says so instead of "no skill yet".
import { ScrollText } from "lucide-react";
import { NotYet } from "@/chat/inside/Block";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { Line } from "@/heinzel/page/Line";
import { t } from "@/i18n";
import { useCalendarZone } from "@/layout/agenda";
import { HeinzelSkills, type Leave } from "./HeinzelSkills";
import { closedWords } from "./ofHeinzel";
import { useSkillsOf } from "./queries";

export function SkillsLine({
  sessionId,
  name,
  jobs,
  newest,
  leave,
  opened,
}: {
  sessionId: string;
  name: string;
  jobs: HeinzelJobs | undefined;
  /** Id of the newest message: the answer may have written a skill. */
  newest: string;
  leave: Leave;
  opened: boolean;
}) {
  const read = useSkillsOf(sessionId, newest);
  const zone = useCalendarZone();
  const asks = jobs?.asks ?? [];
  const says = read.data
    ? closedWords(read.data, { sessionId, name, asks }, zone)
    : t(read.isError ? "skills.of.failed" : "skills.of.loading", { name });
  return (
    <Line sign={<ScrollText aria-hidden />} says={says} opened={opened}>
      {read.data ? (
        <HeinzelSkills
          key={sessionId}
          {...{ sessionId, name, asks, leave }}
          known={read.data}
          readAt={read.dataUpdatedAt}
        />
      ) : (
        <NotYet read={read} failed={t("inside.failed")} />
      )}
    </Line>
  );
}
