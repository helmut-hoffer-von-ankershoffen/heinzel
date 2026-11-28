// A field with a list of known values under it: type to filter, arrows to move, Enter or a tap to take one. With
// `free`, any typed text is taken too (on Enter or when the field is left); without it, only a listed value. The value
// it holds is always shown as it is, listed or not, and nothing is handed back until the person takes something.
import { useId, useMemo, useRef, useState } from "react";
import { AnchoredPopover } from "@/components/AnchoredPopover";
import { cn } from "@/lib/utils";

export type ComboOption = { value: string; label?: string };

const SHOWN = 60;

type Props = {
  id?: string;
  label: string;
  value: string;
  options: ComboOption[];
  /** Any typed text may be taken, not only a listed value. */
  free: boolean;
  disabled?: boolean;
  placeholder?: string;
  className?: string;
  /** Clear the field after a take: it adds to a list (chips) instead of holding a value. */
  clearOnTake?: boolean;
  onTake: (value: string) => void;
};

const field =
  "h-8 w-full rounded-lg border border-border bg-input px-2 text-sm outline-none focus:border-muted-foreground/50 disabled:opacity-50";

export function Combobox({
  id,
  label,
  value,
  options,
  free,
  disabled,
  placeholder,
  className,
  clearOnTake = false,
  onTake,
}: Props) {
  const [text, setText] = useState<string | null>(null); // null: not edited, the field shows `value`
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const shown = text ?? value;
  const needle = (text ?? "").trim().toLowerCase();
  const matches = useMemo(
    () =>
      (needle
        ? options.filter(
            (option) =>
              option.value.toLowerCase().includes(needle) || option.label?.toLowerCase().includes(needle) === true,
          )
        : options
      ).slice(0, SHOWN),
    [options, needle],
  );
  const reset = () => {
    setText(null);
    setOpen(false);
    setActive(-1);
  };
  const take = (next: string) => {
    const word = next.trim();
    const listed = options.some((option) => option.value === word);
    reset();
    if (!word || (!free && !listed)) return;
    if (clearOnTake || word !== value) onTake(word);
  };
  return (
    <div className={cn("relative min-w-0", className)}>
      <input
        ref={input}
        id={id}
        role="combobox"
        aria-label={id ? undefined : label}
        aria-autocomplete="list"
        aria-expanded={open && matches.length > 0}
        aria-controls={listId}
        aria-activedescendant={open && matches[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={clearOnTake ? (text ?? "") : shown}
        placeholder={placeholder}
        disabled={disabled}
        onFocus={() => setOpen(true)}
        onClick={() => setOpen(true)}
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
          setActive(-1);
        }}
        onBlur={() => {
          if (text !== null && free) take(text);
          else reset();
        }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setOpen(true);
            setActive((index) => Math.min(index + 1, matches.length - 1));
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setActive((index) => Math.max(index - 1, 0));
          } else if (event.key === "Enter") {
            event.preventDefault();
            const picked = open ? matches[active] : undefined;
            if (picked) take(picked.value);
            else if (text !== null) take(text);
            else setOpen(false);
          } else if (event.key === "Escape") {
            if (open || text !== null) event.stopPropagation();
            reset();
          }
        }}
        className={field}
      />
      {open && !disabled && matches.length > 0 && (
        <AnchoredPopover anchor={input} className="w-72 max-w-[calc(100vw-2rem)]">
          <div id={listId} role="listbox" aria-label={label} className="max-h-64 overflow-y-auto">
            {matches.map((option, index) => (
              <div
                key={option.value}
                id={`${listId}-${index}`}
                role="option"
                tabIndex={-1}
                aria-selected={index === active}
                // Keep the focus in the field: a blur first would take the typed text instead.
                onMouseDown={(event) => event.preventDefault()}
                onMouseEnter={() => setActive(index)}
                onClick={() => take(option.value)}
                onKeyDown={() => undefined}
                className={cn(
                  "flex min-h-8 cursor-pointer items-baseline gap-2 rounded-lg px-2.5 py-1.5 text-sm",
                  index === active && "bg-accent",
                  option.value === value && "font-medium",
                )}
              >
                <span className="truncate">{option.label ?? option.value}</span>
                {option.label && option.label !== option.value && (
                  <span className="ml-auto truncate text-xs text-muted-foreground">{option.value}</span>
                )}
              </div>
            ))}
          </div>
        </AnchoredPopover>
      )}
    </div>
  );
}
