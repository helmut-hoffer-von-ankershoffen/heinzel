// A text or number field that keeps a keystroke an unrelated render races (bead p0hz, 3z3q). A controlled <input>
// writes its older state back when a commit lands between the browser's edit and React's input event, and the
// character is lost. This one is uncontrolled: the browser owns what is typed, `onValue` mirrors it into state, and
// only a real change of `value` from elsewhere (a suggestion applied, a draft restored) is written into the field.
import { type ComponentProps, useLayoutEffect, useRef } from "react";

type Props = Omit<ComponentProps<"input">, "value" | "defaultValue" | "onChange" | "ref"> & {
  value: string | number;
  onValue: (value: string) => void;
};

export function StableInput({ value, onValue, ...props }: Props) {
  const field = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => {
    const element = field.current;
    if (element && element.value !== String(value)) element.value = String(value);
  }, [value]);
  return <input {...props} ref={field} defaultValue={value} onChange={(event) => onValue(event.target.value)} />;
}
