// A choice shows at once, so only one that takes long needs a word: hz has not answered for a second.
import { t } from "@/i18n";

export const Saving = ({ of: { slow } }: { readonly of: { readonly slow: boolean } }) =>
  slow ? (
    <p role="status" className="text-muted-foreground text-sm">
      {t("page.saving")}
    </p>
  ) : null;
