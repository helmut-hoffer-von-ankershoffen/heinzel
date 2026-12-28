// A file of the chat onto this device.
import { keepFile } from "@/lib/keepFile";

export async function saveFile(file: { content: string; name: string }, name: string): Promise<void> {
  const raw = Uint8Array.from(atob(file.content), (letter) => letter.charCodeAt(0));
  // Never as a page or a picture with a script in it: it is only saved, not shown.
  await keepFile(new File([raw], name, { type: "application/octet-stream" }));
}
