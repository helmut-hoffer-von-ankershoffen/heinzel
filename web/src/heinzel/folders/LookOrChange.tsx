// What a Heinzel may do in a folder: the same two choices where it is given and where it is taken back.
import { Eye, PenLine } from "lucide-react";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";

export function LookOrChange({
  legend,
  labelledBy,
  change,
  onChoose,
}: {
  legend: string;
  labelledBy?: string;
  change: boolean;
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
      onSelect={(chosen) => {
        if (chosen !== value(change)) onChoose(chosen === "change");
      }}
    />
  );
}
