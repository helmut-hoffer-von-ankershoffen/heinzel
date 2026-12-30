// Whose names of towns stand here: their licences ask for it wherever a town is shown with its place (ADR 0251).
import type { SchemaPlacesView } from "@/api/client";
import { t } from "@/i18n";

/** Whose names these are: hz's own list is from GeoNames; a name with a credit is from the map online. */
export function Names({ view }: { view: SchemaPlacesView }) {
  const credit = [view.you.place, view.workspace.place].map((place) => place?.credit).find(Boolean);
  if (!view.towns) return null;
  return (
    <p className="text-xs text-muted-foreground">{credit ? t("places.namesOnline", { credit }) : t("places.names")}</p>
  );
}
