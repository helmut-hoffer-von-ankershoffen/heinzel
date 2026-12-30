// One line of the menu behind the plus: a sign, its words, what stands at its right, and what is said below them.
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";

export function MenuLine({
  sign: Sign,
  aside,
  below,
  children,
  ...props
}: {
  sign: LucideIcon;
  aside?: ReactNode;
  below?: string | undefined;
  children: string;
} & React.ComponentProps<"button">) {
  return (
    <Button
      type="button"
      role="menuitem"
      variant="ghost"
      data-find={children}
      className="h-auto min-h-11 w-full justify-start gap-3 px-3 py-1 text-base font-normal aria-expanded:bg-accent sm:min-h-10 sm:text-sm pointer-coarse:min-h-11 [&_svg]:size-5 [&_svg]:text-icon"
      {...props}
    >
      <Sign aria-hidden="true" />
      <span className="min-w-0 flex-1 text-left">
        {children}
        {/* On a line of its own: a place's name may be long, and is shown whole. */}
        {below && <span className="block whitespace-normal break-words text-muted-foreground text-xs"> {below}</span>}
      </span>
      {aside}
    </Button>
  );
}
