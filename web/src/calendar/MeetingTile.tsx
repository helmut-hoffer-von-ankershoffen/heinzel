// The first tile of Today uses the live meeting cards. Its width is a browser preference, and it goes away while the
// calendar sidebar is open so the same meeting is not shown twice.
import { ArrowUpRight, Columns2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { refusedRead } from "@/api/standing";
import { SIZES } from "@/components/Contributions";
import { PaneAction, PaneChrome } from "@/components/PaneActions";
import { t } from "@/i18n";
import { isExpiredSignIn, SignInProblem } from "@/layout/SignInProblem";
import { useSignedIn } from "@/layout/signedIn";
import { useFollows } from "@/lib/useFollows";
import { cn } from "@/lib/utils";
import { MeetingCards } from "./MeetingCards";
import { notConnected, useMeetings } from "./meetings";

const SIZE_KEY = "hz.calendar.today.size";
type Size = "small" | "medium";

function keptSize(): Size {
  try {
    return localStorage.getItem(SIZE_KEY) === "medium" ? "medium" : "small";
  } catch {
    return "small";
  }
}

function TileFrame({
  heading,
  size,
  onResize,
  onOpen,
  unread,
  children,
}: {
  heading: string;
  size: Size;
  onResize: () => void;
  onOpen?: () => void;
  unread?: boolean;
  children: ReactNode;
}) {
  return (
    <li
      ref={useFollows()}
      data-widget="meeting-tile"
      data-size={size}
      className={cn(
        "relative flex min-w-0 flex-col gap-2 self-start rounded-lg border-l-4 bg-card p-3 text-sm shadow-sm",
        unread ? "border-l-warn" : "row-span-2 border-l-border",
        SIZES[size],
      )}
    >
      {onOpen && (
        <PaneChrome>
          <PaneAction
            ghost
            icon={Columns2}
            aria-pressed={size === "medium"}
            className="hidden aria-pressed:bg-muted @[31rem]:inline-flex"
            onClick={onResize}
          >
            {t("calendar.tile.twoColumns")}
          </PaneAction>
          <PaneAction ghost icon={ArrowUpRight} data-widget-open="" onClick={onOpen}>
            {t("calendar.openCalendar")}
          </PaneAction>
        </PaneChrome>
      )}
      <h2
        className={cn(
          "flex min-h-8 items-center font-semibold",
          onOpen && "pr-10 pointer-coarse:min-h-11 pointer-coarse:pr-12 @[31rem]:pr-20 @[31rem]:pointer-coarse:pr-24",
        )}
      >
        {heading}
      </h2>
      {children}
    </li>
  );
}

export function MeetingTile({ onOpen }: { onOpen?: () => void }) {
  const cards = useMeetings();
  const signedIn = useSignedIn();
  const [size, setSize] = useState<Size>(keptSize);
  const resize = () => {
    const next = size === "small" ? "medium" : "small";
    setSize(next);
    try {
      localStorage.setItem(SIZE_KEY, next);
    } catch {
      // The control still works in this view when storage is unavailable.
    }
  };

  if (refusedRead(cards.error)) return null;
  const problem = cards.data?.problem;
  if (problem)
    return notConnected(problem) ? null : (
      <TileFrame heading={t("calendar.tile.unread")} size={size} onResize={resize} onOpen={onOpen} unread>
        {isExpiredSignIn(problem) ? (
          <SignInProblem problem={problem} />
        ) : (
          <p className="text-xs text-muted-foreground">{t("calendar.tile.unreadHint")}</p>
        )}
      </TileFrame>
    );

  if (!cards.data || !(cards.data.first || cards.data.asked || cards.data.overlap || cards.data.unread))
    return signedIn ? (
      <li className="min-w-0 self-start rounded-lg border-l-4 border-l-ok bg-card p-3 text-sm shadow-sm">
        <p role="status" className="wrap-anywhere">
          {signedIn}
        </p>
      </li>
    ) : null;

  return (
    <TileFrame heading={t("calendar.title")} size={size} onResize={resize} onOpen={onOpen}>
      {signedIn && (
        <p role="status" className="text-xs wrap-anywhere text-muted-foreground">
          {signedIn}
        </p>
      )}
      <MeetingCards variant="tile" />
    </TileFrame>
  );
}
