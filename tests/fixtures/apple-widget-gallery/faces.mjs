// Fifteen made-up Heinzels from the app's own drawing code, as SVG: node faces.mjs ARTWORK.js DIRECTORY
import { readFileSync, writeFileSync } from "node:fs";

const [, , artwork, directory] = process.argv;
const heinzelSvg = new Function(`${readFileSync(artwork, "utf8")}\nreturn heinzelSvg;`)();
const looks = [
  ["grown", "short", "regular", "red", "green", "waiting"],
  ["young", "none", "slim", "rust", "blue", "hammering"],
  ["old", "long", "round", "ochre", "purple", "done"],
  ["grown", "none", "slim", "green", "red-brown", "blocked"],
  ["old", "short", "regular", "teal", "ochre", "hammering"],
  ["young", "none", "round", "blue", "teal", "asleep"],
  ["grown", "long", "round", "purple", "slate", "dozing"],
  ["baby", "none", "round", "slate", "rose", "waiting"],
  ["old", "long", "slim", "red", "green", "dozing"],
  ["grown", "short", "slim", "rust", "blue", "done"],
  ["young", "short", "regular", "ochre", "purple", "paused"],
  ["grown", "none", "round", "green", "red-brown", "dozing"],
  ["old", "none", "regular", "teal", "ochre", "asleep"],
  ["young", "none", "slim", "blue", "teal", "watching"],
  ["grown", "long", "regular", "purple", "slate", "dozing"],
];
looks.forEach(([age, beard, build, hat, shirt, state], index) => {
  writeFileSync(`${directory}/${index}.svg`, heinzelSvg({ age, beard, build, hat, shirt, state }, "bust"));
  const calm = ["waiting", "blocked"].includes(state) ? "dozing" : state;
  writeFileSync(`${directory}/${index}-calm.svg`, heinzelSvg({ age, beard, build, hat, shirt, state: calm }, "bust"));
});
