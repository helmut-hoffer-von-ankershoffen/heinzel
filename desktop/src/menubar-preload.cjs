const { contextBridge, ipcRenderer } = require("electron");

// The menu bar panel's page gets one operation: post a panel message (ready, height, close, open the calendar or a
// chat). The main process checks the sender and every field; nothing else of the desktop reaches this page.
contextBridge.exposeInMainWorld("heinzelDesktop", Object.freeze({
  clientFlavor: "electron",
  menuBar: Object.freeze({
    post: (message) => ipcRenderer.send("hz:menubar", message),
  }),
}));
