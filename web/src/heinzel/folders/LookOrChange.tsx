// What a Heinzel may do in a folder: the same two choices where it is given and where it is taken back.
import { Eye, PenLine } from "lucide-react";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";

export function LookOrChange({
  legend,
  labelledBy,
  change,
  asked = null,
  onChoose,
}: {
  legend: string;
  labelledBy?: string;
  change: boolean;
  /** The choice hz is being asked for. */
  asked?: boolean | null;
  onChoose: (change: boolean) => void;
}) {
  const value = (on: boolean) => (on ? "change" : "look");
  return (
    <SegmentedControl
      legend={legend}
      labelledBy={labelledBy}
      segments={[
        { value: "look", label: t("folders.look"), icon: Eye },
        { value: "change", label: t("folders.change"), icon: PenLine },
      ]}
      value={value(change)}
      busy={asked === null ? null : value(asked)}
      onSelect={(chosen) => {
        if (chosen !== value(change)) onChoose(chosen === "change");
      }}
    />
  );
}
