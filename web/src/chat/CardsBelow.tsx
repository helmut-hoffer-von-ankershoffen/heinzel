// How many questions wait below what the chat shows: none of them moves the one before the person, so this says that they
// are there. It lies on the lower edge of the list, under a card's buttons and never over them, and takes no place of its
// own and no press.
import { ArrowDown } from "lucide-react";
import { t } from "@/i18n";
import type { Below } from "@/lib/cardInView";

export function CardsBelow({ count, more }: Below) {
  const words = more
    ? t(count === 1 ? "chat.card.belowMore" : "chat.card.belowMoreSome", { count })
    : t(count === 1 ? "chat.card.below" : "chat.card.belowSome", { count });
  return (
    <div role="status" className="pointer-events-none relative z-10 my-0! h-0">
      {count > 0 && (
        <p className="absolute inset-x-0 -top-3 mx-auto flex h-6 w-fit items-center gap-1 rounded-full border border-warn bg-card px-2.5 text-xs">
          <ArrowDown aria-hidden className="size-3" />
          {words}
        </p>
      )}
    </div>
  );
}
