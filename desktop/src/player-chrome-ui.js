/* Dedicated local renderer: no product bridge, URLs, markup or scripts from the provider. */
const bridge = window.playerChrome;
const status = document.getElementById("status");
const send = (request) => bridge.command(request).catch(() => { status.textContent = "Player controls unavailable"; });
for (const button of document.querySelectorAll("[data-action]")) {
  button.addEventListener("click", () => send({ action: button.dataset.action }));
}
for (const [id, action] of [["volume", "volume"], ["width", "resize"]]) {
  document.getElementById(id).addEventListener("change", (event) => send({ action, value: Number(event.target.value) }));
}
const move = document.getElementById("move");
const heading = document.getElementById("floating-heading");
let cardLayout;
let start;
const beginMove = (event) => {
  if (event.currentTarget === heading && event.target.closest("button")) return;
  start = { x: event.screenX, y: event.screenY, card: cardLayout,
    scale: cardLayout ? cardLayout.width / window.innerWidth : 1 };
  move.setPointerCapture(event.pointerId);
};
heading.addEventListener("pointerdown", beginMove);
move.addEventListener("pointerdown", beginMove);
const place = (event) => {
  if (!start?.card) return;
  send({ action: "place", x: Math.round(start.card.x + (event.screenX - start.x) * start.scale),
    y: Math.round(start.card.y + (event.screenY - start.y) * start.scale) });
};
move.addEventListener("pointermove", place);
move.addEventListener("pointerup", (event) => {
  if (start?.card) place(event);
  else if (start) send({ action: "move", x: event.screenX - start.x, y: event.screenY - start.y });
  start = null;
});
move.addEventListener("lostpointercapture", () => { start = null; });
move.addEventListener("keydown", (event) => {
  const delta = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }[event.key];
  if (delta) { event.preventDefault(); send({ action: "move", x: delta[0], y: delta[1] }); }
});

const controls = document.getElementById("controls");
const grip = document.getElementById("resize-grip");
let floatingWidth = 0;
bridge.onLayout((card) => {
  cardLayout = card;
  document.body.classList.toggle("floating", Boolean(card));
  heading.hidden = grip.hidden = !card;
  controls.style.top = card ? card.controlsTop + "px" : "";
  controls.style.height = card ? card.controlsHeight + "px" : "";
  document.getElementById("station").textContent = card?.title ?? "";
  floatingWidth = card?.width ?? 0;
  if (card) document.getElementById("width").value = String(card.width);
});
const resize = (width) => send({ action: "resize", value: Math.round(Math.max(202, Math.min(1200, width))) });
let gesture;
grip.addEventListener("pointerdown", (event) => {
  gesture = { x: event.screenX, y: event.screenY, width: floatingWidth, scale: floatingWidth / window.innerWidth,
    aspect: window.innerWidth / Math.max(1, window.innerHeight) };
  grip.setPointerCapture(event.pointerId);
});
grip.addEventListener("pointermove", (event) => {
  if (!gesture) return;
  const dx = event.screenX - gesture.x, dy = (event.screenY - gesture.y) * gesture.aspect;
  resize(gesture.width + (Math.abs(dx) >= Math.abs(dy) ? dx : dy) * gesture.scale);
});
grip.addEventListener("lostpointercapture", () => { gesture = null; });
grip.addEventListener("keydown", (event) => {
  const step = event.shiftKey ? 64 : 16;
  const target = { Home: 202, End: 1200, ArrowLeft: floatingWidth - step, ArrowRight: floatingWidth + step };
  if (Object.hasOwn(target, event.key)) { event.preventDefault(); resize(target[event.key]); }
});
