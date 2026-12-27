// A text with its signs: a chosen thing stands in it with its icon in the place of the "@", as wide as the plain text,
// so that a layer over the field and the field itself break their lines at the same words.
import { File, Folder, type LucideIcon, NotebookText, Plug, UserRound } from "lucide-react";
import { type RefObject, useLayoutEffect, useRef } from "react";
import { cn } from "@/lib/utils";
import { endOf, type PointKind, type Sign } from "./signs";

const ICON: Record<PointKind, LucideIcon> = {
  file: File,
  folder: Folder,
  note: NotebookText,
  heinzel: UserRound,
  connector: Plug,
};
export function PointSign({ kind, className }: { kind: PointKind; className?: string }) {
  const Icon = ICON[kind];
  return <Icon aria-hidden="true" className={className} />;
}

export function SignText({ text, signs, className }: { text: string; signs: Sign[]; className?: string }) {
  let end = 0;
  const parts = signs.map((sign) => {
    const before = text.slice(end, sign.start);
    end = endOf(sign);
    return (
      <span key={sign.start}>
        {before}
        <span
          data-sign={sign.kind}
          // The ring makes it a little larger without moving a letter.
          className={cn("rounded-sm box-decoration-clone bg-foreground/12 ring-2 ring-foreground/12", className)}
        >
          <span className="relative">
            <span className="opacity-0">@</span>
            <PointSign kind={sign.kind} className="absolute inset-x-0 top-1/2 m-auto size-[0.9em] -translate-y-1/2" />
          </span>
          {sign.name}
        </span>
      </span>
    );
  });
  return (
    <>
      {parts}
      {text.slice(end)}
    </>
  );
}

const LIKE = [
  ...["fontFamily", "fontSize", "fontWeight", "fontStyle", "fontFeatureSettings", "letterSpacing", "lineHeight"],
  ...["paddingTop", "paddingBottom", "paddingLeft", "paddingRight", "textAlign", "direction"],
] as const;

/** What one sees of the field's text while there is a sign in it. The field's own letters are clear then. */
export function SignLayer({
  field,
  text,
  signs,
}: {
  field: RefObject<HTMLTextAreaElement | null>;
  text: string;
  signs: Sign[];
}) {
  const layer = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const [own, input] = [layer.current, field.current];
    if (!own || !input) return;
    const follow = () => {
      const style = getComputedStyle(input) as unknown as Record<string, string>;
      for (const name of LIKE) (own.style as unknown as Record<string, string>)[name] = style[name] ?? "";
      own.style.right = `${input.offsetWidth - input.clientWidth}px`; // beside a scroll bar that takes room
      own.scrollTop = input.scrollTop;
    };
    follow();
    input.addEventListener("scroll", follow, { passive: true });
    const sizes = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(follow);
    sizes?.observe(input);
    return () => {
      input.removeEventListener("scroll", follow);
      sizes?.disconnect();
    };
  });
  return (
    <div
      ref={layer}
      aria-hidden="true"
      data-sign-layer=""
      className="pointer-events-none absolute inset-0 overflow-hidden whitespace-pre-wrap break-words"
    >
      <SignText text={text} signs={signs} />
      {"\u200b"}
    </div>
  );
}
