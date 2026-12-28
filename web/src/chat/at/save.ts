// A file of the chat onto this device: an iPhone and iPad ask where it goes, a computer puts it into its downloads.
import { isIOS } from "@/lib/browser";

export async function saveFile(file: { content: string; name: string }, name: string): Promise<void> {
  const raw = Uint8Array.from(atob(file.content), (letter) => letter.charCodeAt(0));
  // Never as a page or a picture with a script in it: it is only saved, not shown.
  const whole = new File([raw], name, { type: "application/octet-stream" });
  if (isIOS() && navigator.canShare?.({ files: [whole] })) {
    try {
      return await navigator.share({ files: [whole] });
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === "AbortError") return; // the person closed it
    }
  }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(whole);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}
