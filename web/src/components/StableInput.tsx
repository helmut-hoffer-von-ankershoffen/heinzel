// Text fields and selects that keep what a person enters while an unrelated render races it (bead p0hz, 3z3q). A
// controlled field writes its older state back when a commit lands between the browser's edit and React's event, and
// the character (or the pick) is lost. These are uncontrolled: the browser owns what is entered, `onValue` mirrors it
// into state, and only a real change of `value` from elsewhere (a suggestion applied, a draft restored) is written into
// the field.
import { type ChangeEvent, type ComponentProps, type RefObject, useLayoutEffect, useRef } from "react";
import { GROWING, useGrowingField } from "@/lib/growingField";
import { cn } from "@/lib/utils";

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
type Stable<Tag extends "input" | "textarea" | "select", Element extends Field> = Omit<
  ComponentProps<Tag>,
  "value" | "defaultValue" | "onChange" | "ref"
> & {
  value: string | number;
  onValue: (value: string) => void;
  ref?: RefObject<Element | null>;
};

function useStableField<Element extends Field>(
  value: string | number,
  ref: RefObject<Element | null> | undefined,
  entered?: RefObject<string | null>,
) {
  const own = useRef<Element>(null);
  const field = ref ?? own;
  // The browser owns the field from the start. One that nobody has typed in yet still follows its default value, which
  // React writes on every render, and Chromium puts the cursor back to the start each time.
  useLayoutEffect(() => {
    if (field.current) field.current.value = String(field.current.value);
  }, [field]);
  useLayoutEffect(() => {
    const element = field.current;
    const next = String(value);
    const mirrored = entered?.current === next;
    if (entered) entered.current = null;
    // The browser may already have applied the next keystroke when the previous one's state is committed.
    if (element && !mirrored && element.value !== next) element.value = next;
  }, [value, field, entered]);
  return field;
}

function useStableText<Element extends HTMLInputElement | HTMLTextAreaElement>(
  value: string | number,
  ref: RefObject<Element | null> | undefined,
  onValue: (value: string) => void,
) {
  const entered = useRef<string | null>(null);
  const field = useStableField(value, ref, entered);
  const change = (event: ChangeEvent<Element>) => {
    const next = event.currentTarget.value;
    entered.current = next;
    onValue(next);
  };
  return [field, change] as const;
}

export function StableInput({ value, onValue, ref, ...props }: Stable<"input", HTMLInputElement>) {
  const [field, change] = useStableText(value, ref, onValue);
  return <input {...props} ref={field} defaultValue={value} onChange={change} />;
}

export function StableTextarea({
  value,
  onValue,
  ref,
  grows = false,
  className,
  ...props
}: Stable<"textarea", HTMLTextAreaElement> & {
  /** As high as its text, from `rows` up to a third of the window. */
  grows?: boolean;
}) {
  const [field, change] = useStableText(value, ref, onValue);
  useGrowingField(field, String(value), grows);
  return (
    <textarea
      {...props}
      className={cn(className, grows && GROWING)}
      ref={field}
      defaultValue={value}
      onChange={change}
    />
  );
}

export function StableSelect({ value, onValue, ref, ...props }: Stable<"select", HTMLSelectElement>) {
  const field = useStableField(value, ref);
  return <select {...props} ref={field} defaultValue={value} onChange={(event) => onValue(event.target.value)} />;
}
