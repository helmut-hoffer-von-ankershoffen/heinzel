import { Menu } from "lucide-react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export function NavigationButton({ open }: { open?: () => void }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      aria-label={t("nav.openMenu")}
      title={t("nav.openMenu")}
      aria-haspopup="dialog"
      className="size-11 shrink-0 rounded-full"
      onClick={(event) => {
        event.currentTarget.focus({ preventScroll: true });
        open?.();
      }}
    >
      <Menu aria-hidden />
    </Button>
  );
}
