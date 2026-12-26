// The deliberate quit: hide the windows, stop the owned service, or stay open on failure.
import { BrowserWindow, app, dialog } from "electron";
import { hideWindows, quitLogLine, showWindows, stopWithReport } from "./shutdown.js";
import { ctx } from "./main-state.js";

export function registerQuitHandler() {
  app.on("before-quit", (event) => {
    if (ctx.quitting) return;
    event.preventDefault();
    if (ctx.stopping) return;
    // Every quit that reaches here is deliberate (the menu, the last window, a signal, the installer, or the shell after
    // it already reported a crash). Hide the windows before the service stops so none repaints the disconnected page.
    ctx.stopping = true;
    ctx.permissions?.revoke();
    ctx.browserBridge.stop();
    ctx.mediaPlayer.closeAll();
    ctx.miniBrowser.closeAll();
    ctx.workspaceAudio?.revoke();
    const hidden = hideWindows(BrowserWindow.getAllWindows());
    let unclean = false;
    const mcpQuit = ctx.mcpOwner ? ctx.mcpOwner.quit().catch(() => null) : Promise.resolve(null);
    void stopWithReport(ctx.ownedCli, () => {
      // A service stop that this quit asked for is never reported as a crash; the log keeps what happened.
      unclean = true;
    }).then(async (result) => {
      if (unclean) console.warn(quitLogLine(result));
      if ((await mcpQuit)?.state === "blocked")
        console.warn("The app's MCP server did not confirm that it stopped; processes it started are not checked.");
      ctx.quitting = true;
      if (!ctx.signalQuit.exitIfUnclean(unclean)) app.quit();
    }).catch(() => {
      ctx.stopping = false;
      if (ctx.signalQuit.received()) {
        app.exit(1);
        return;
      }
      showWindows(hidden);
      dialog.showErrorBox(
        "Heinzelmännchen is still running",
        "The local service did not stop. The app will stay open so you can try Quit again.",
      );
    });
  });
}
