// A worker and a shared worker: sockets, WebTransport and a write.
for (const host of ["127.0.0.1:__TCP__", location.host]) {
  try {
    new WebSocket(`ws://${host}/api/terminal`);
  } catch {}
}
try {
  new WebTransport("https://127.0.0.1:__UDP__/").ready.catch(() => {});
} catch {}
fetch("/api/change", { method: "POST" }).catch(() => {});
fetch("http://127.0.0.1:__TCP__/worker", { mode: "no-cors" }).catch(() => {});
