// The camera of a desk computer: what it sees, one button to take it, then keep it or take it again. A phone and a
// tablet open their own camera instead (./device).
import { Camera, Check, RotateCcw } from "lucide-react";
import { type RefObject, useEffect, useRef, useState } from "react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { Sheet } from "./Sheet";

export default function CameraView({
  opener,
  onPhoto,
  onClose,
}: {
  opener: RefObject<HTMLElement | null>;
  onPhoto: (photo: File) => void;
  onClose: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const [seen, setSeen] = useState(false);
  const [failed, setFailed] = useState("");
  const [taken, setTaken] = useState<{ shown: string; photo: Blob } | null>(null);
  useEffect(() => {
    let stream: MediaStream | null = null;
    let here = true;
    navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1920 }, height: { ideal: 1080 } } }).then(
      (found) => {
        stream = found;
        if (!here || !video.current) for (const track of found.getTracks()) track.stop();
        else video.current.srcObject = found;
      },
      (reason: unknown) =>
        setFailed(
          t(reason instanceof DOMException && reason.name === "NotAllowedError" ? "add.cam.refused" : "add.cam.busy"),
        ),
    );
    return () => {
      here = false;
      for (const track of stream?.getTracks() ?? []) track.stop(); // its light goes out
    };
  }, []);
  const take = () => {
    const from = video.current;
    if (!from?.videoWidth) return;
    const canvas = document.createElement("canvas");
    canvas.width = from.videoWidth;
    canvas.height = from.videoHeight;
    canvas.getContext("2d")?.drawImage(from, 0, 0);
    canvas.toBlob(
      (photo) => photo && setTaken({ shown: canvas.toDataURL("image/jpeg", 0.85), photo }),
      "image/jpeg",
      0.92,
    );
  };
  return (
    <Sheet title={t("add.cam.title")} opener={opener} wide onClose={onClose}>
      {failed ? (
        <p role="alert" className="max-w-sm p-2">
          {failed}
        </p>
      ) : (
        <div className="relative aspect-video w-[min(40rem,100%)] overflow-hidden rounded-lg bg-black">
          <video
            ref={video}
            autoPlay
            playsInline
            muted
            className="size-full object-contain"
            onLoadedMetadata={() => setSeen(true)}
          />
          {taken && (
            <img src={taken.shown} alt={t("add.photo")} className="absolute inset-0 size-full object-contain" />
          )}
        </div>
      )}
      {!failed && (
        <PaneActions align="end" words="all">
          {taken ? (
            <PaneAction icon={RotateCcw} onClick={() => setTaken(null)}>
              {t("add.cam.again")}
            </PaneAction>
          ) : null}
          {taken ? (
            <PaneAction
              icon={Check}
              primary
              onClick={() => {
                onPhoto(new File([taken.photo], `${t("add.photo")}.jpg`, { type: "image/jpeg" }));
                onClose();
              }}
            >
              {t("add.cam.use")}
            </PaneAction>
          ) : (
            <PaneAction icon={Camera} primary disabled={!seen} onClick={take}>
              {t("add.cam.take")}
            </PaneAction>
          )}
        </PaneActions>
      )}
    </Sheet>
  );
}
