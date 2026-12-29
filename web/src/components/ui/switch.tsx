// On or off, at once: the switch of every setting. The words beside it name it (`labelledBy`).
import { cn } from "@/lib/utils";

type SwitchProps = {
  id?: string;
  labelledBy?: string;
  describedBy?: string;
  on: boolean;
  disabled: boolean;
  onToggle: () => void;
};

export function Switch({ id, labelledBy, describedBy, on, disabled, onToggle }: SwitchProps) {
  return (
    <button
      id={id}
      type="button"
      role="switch"
      aria-checked={on}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
      disabled={disabled}
      onClick={onToggle}
      // On touch the hit area grows to 44 px around the same 40 x 24 switch; the row's layout stays.
      className="relative flex h-6 w-10 shrink-0 items-center justify-center disabled:opacity-50 pointer-coarse:after:absolute pointer-coarse:after:-inset-x-0.5 pointer-coarse:after:-inset-y-2.5 pointer-coarse:after:content-['']"
    >
      <span
        aria-hidden
        className={cn(
          "relative block h-6 w-10 shrink-0 rounded-full transition-colors",
          on ? "bg-switch" : "bg-accent",
        )}
      >
        <span
          className={cn(
            "absolute top-0.5 left-0.5 size-5 rounded-full bg-white shadow transition-transform",
            on && "translate-x-4",
          )}
        />
      </span>
    </button>
  );
}
