// A widget that shows a whole text (`TextWidget`, ADR 0056): a Heinzel's report, or a post that waits for a yes. The
// card is as high as the text needs, with nothing to scroll or unfold in it. A press on the picture and the name opens
// the chat of the Heinzel that wrote it. The text is somebody's data: small Markdown, no picture, no HTML, no command.
import type { components } from "@/api/schema";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { momentWords } from "@/heinzel/jobs/when";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { useMinute } from "@/lib/minute";

export type WholeText = components["schemas"]["TextWidget"];

/** The chat a press opens, and what the press is called; none when no Heinzel wrote it. */
export const chatOf = ({ heinzel }: WholeText) =>
  heinzel
    ? {
        effect: { kind: "navigate", path: `/heinzel?chat=${heinzel.session_id}` } as const,
        label: t("contrib.text.chat", { name: heinzel.name }),
      }
    : null;

/** "Helga, today at 07:00": who wrote it and when, in words that stay true tomorrow. */
function Origin({ widget }: { widget: WholeText }) {
  const now = useMinute();
  const when = widget.made_at && momentWords(widget.made_at.at, undefined, now);
  const name = widget.heinzel?.name;
  if (!when && !name) return null;
  return (
    <p className="text-xs text-muted-foreground">
      {when && name ? t("contrib.text.by", { name, when }) : when ? t("contrib.text.made", { when }) : name}
    </p>
  );
}

export function TextCard({ widget, onOpen }: { widget: WholeText; onOpen: () => void }) {
  const chat = chatOf(widget);
  return (
    <>
      <div data-widget-head="">
        <div className="relative -m-1 flex max-w-full items-center gap-3 p-1 sm:w-fit">
          {chat && (
            <Button
              type="button"
              variant="ghost"
              aria-label={chat.label}
              title={chat.label}
              onClick={onOpen}
              className="absolute inset-0 h-auto"
            />
          )}
          {widget.heinzel && (
            <HeinzelAvatar
              view="bust"
              {...appearanceLook(widget.heinzel.look)}
              className="pointer-events-none relative size-10 shrink-0 overflow-hidden"
            />
          )}
          <div className="pointer-events-none relative min-w-0 [overflow-wrap:anywhere]">
            <h3 className="font-semibold">{widget.title}</h3>
            <Origin widget={widget} />
          </div>
        </div>
      </div>
      <Prose small className="mt-2 text-sm">
        {widget.text}
      </Prose>
    </>
  );
}
