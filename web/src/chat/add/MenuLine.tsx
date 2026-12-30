// One line of the menu behind the plus: a sign, its words, and what stands at its right.
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";

export function MenuLine({
  sign: Sign,
  aside,
  children,
  ...props
}: { sign: LucideIcon; aside?: ReactNode; children: string } & React.ComponentProps<"button">) {
  return (
    <Button
      type="button"
      role="menuitem"
      variant="ghost"
      data-find={children}
      className="h-11 w-full justify-start gap-3 px-3 text-base font-normal aria-expanded:bg-accent sm:h-10 sm:text-sm pointer-coarse:h-11 [&_svg]:size-5 [&_svg]:text-icon"
      {...props}
    >
      <Sign aria-hidden="true" />
      {/* Beside something at the right the words stay whole on one line, and that gives way. */}
      <span className={aside ? "shrink-0 grow text-left" : "flex-1 text-left"}>{children}</span>
      {aside}
    </Button>
  );
}
