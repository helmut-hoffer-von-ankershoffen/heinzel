// `/doctor/activity`: the Doctor's process activity as a page of its own, which the Today process activity card opens.
// Every kind of work by its whole name, the window, the process facts and compute by kind (`hz system doctor activity`).
import { Stethoscope } from "lucide-react";
import { useNavigate } from "react-router";
import { Page } from "@/components/common";
import { ProcessActivity } from "@/components/ProcessActivity";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export function DoctorActivity() {
  const navigate = useNavigate();
  return (
    <Page
      title={t("processActivity.title")}
      intro={t("processActivity.page.intro")}
      actions={
        <Button variant="outline" onClick={() => void navigate("/doctor")}>
          <Stethoscope aria-hidden />
          {t("processActivity.page.back")}
        </Button>
      }
    >
      <ProcessActivity detailed />
    </Page>
  );
}
