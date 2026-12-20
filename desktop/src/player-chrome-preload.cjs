const { contextBridge, ipcRenderer } = require("electron");
if (process.isMainFrame && location.protocol === "file:" && location.pathname.endsWith("/player-chrome.html")) contextBridge.exposeInMainWorld("playerChrome", Object.freeze({
  onLayout: (receive) => ipcRenderer.on("hz:player-chrome-layout", (_event, layout) => receive(layout)),
  command: (request) => ipcRenderer.invoke("hz:player-chrome", request),
}));
