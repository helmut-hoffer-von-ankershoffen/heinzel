// A short word at the top right that a sign-in worked. The row that was connected says it aloud; this one is for the eye,
// for the row may stand further down.
import { Check } from "lucide-react";
import { t } from "@/i18n";
import { useSignedInTo } from "./signedIn";

/** Not longer: it lies over what one presses next. */
const GLANCE = 6000;

export function SignedInNotice() {
  const name = useSignedInTo(GLANCE);
  if (!name) return null;
  return (
    <div aria-hidden className="pointer-events-none sticky top-0 z-10 flex h-0">
      <p className="ml-auto flex h-10 items-center gap-2 rounded-full border border-border bg-popover px-4 text-sm shadow-lg">
        <Check className="size-4 text-switch" />
        {t("places.done", { name })}
      </p>
    </div>
  );
}
