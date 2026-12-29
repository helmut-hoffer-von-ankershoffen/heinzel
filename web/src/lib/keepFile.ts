// A file onto this device: an iPhone and iPad ask where it goes, a computer puts it into its downloads.
import { isIOS } from "@/lib/browser";

export async function keepFile(whole: File): Promise<void> {
  if (isIOS() && navigator.canShare?.({ files: [whole] })) {
    try {
      return await navigator.share({ files: [whole] });
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === "AbortError") return; // the person closed it
    }
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(whole);
  link.download = whole.name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
