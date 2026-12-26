import { Check } from "lucide-react";
import { t } from "@/i18n";

/** hz has it: said where the person looks, right after every change. */
export const Saved = () => (
  <span className="inline-flex items-center gap-1.5">
    <Check aria-hidden className="size-4" />
    {t("jobs.save.saved")}
  </span>
);
