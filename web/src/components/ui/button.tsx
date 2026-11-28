// shadcn/ui's Button, copied so it is ours to change (ADR 0039).
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-lg text-sm font-medium transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        // An action is outlined. Rust (`bg-primary`) is a state, never an action's fill (design/README.md, Actions).
        outline: "border border-border bg-card hover:bg-accent",
        // The one filled action: a dialog's or inline confirmation's committing button, solid ink.
        solid: "bg-foreground text-background hover:inset-ring hover:inset-ring-current",
        // ABI 1 plugin views still pass `default`, once the rust fill: it draws outlined now (ceoe).
        default: "border border-border bg-card hover:bg-accent",
        ghost: "hover:bg-accent",
      },
      size: {
        default: "h-9 px-3",
        sm: "h-8 px-2 text-xs",
        icon: "size-9",
      },
    },
    // An icon-only ghost button is an icon: it takes the theme's icon colour (ADR 0044) unless a state says otherwise.
    compoundVariants: [{ variant: "ghost", size: "icon", className: "text-icon" }],
    defaultVariants: { variant: "outline", size: "default" },
  },
);

export function Button({
  className,
  variant,
  size,
  asChild = false,
  ...props
}: ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  if (variant === "default" && import.meta.env.DEV)
    console.warn('Button variant="default" draws outlined; use "outline", or "solid" for a dialog\'s commit');
  const Component = asChild ? Slot : "button";
  return <Component className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}
