// Every website frame's preload in the built-in browser (registered on its session, not a product preload): it
// exposes no API and sends nothing. It only makes navigator.userAgentData report the brands Chrome reports, which
// main computes (chrome-identity.js) and passes as the renderer argument --hz-chrome-brands=BASE64.
"use strict";

const PREFIX = "--hz-chrome-brands=";
const BRAND = /^[\x20-\x7e]{1,40}$/;
const VERSION = /^\d{1,4}(\.\d{1,6}){0,3}$/;

/** The brand lists from the renderer arguments, or null when absent or malformed. */
function brandsFrom(argv) {
  const raw = (Array.isArray(argv) ? argv : []).find((value) => typeof value === "string" && value.startsWith(PREFIX));
  if (!raw) return null;
  try {
    const data = JSON.parse(atob(raw.slice(PREFIX.length)));
    const valid = (list) => Array.isArray(list) && list.length === 3
      && list.every((item) => item && BRAND.test(item.brand) && VERSION.test(item.version) && Object.keys(item).length === 2);
    return valid(data?.brands) && valid(data?.fullVersionList) ? { brands: data.brands, fullVersionList: data.fullVersionList } : null;
  } catch {
    return null;
  }
}

/** Runs in the page's own world, before its scripts: replace the brand lists, keep everything else Chromium's. */
function installBrands(data) {
  const proto = globalThis.NavigatorUAData?.prototype;
  if (!proto) return;
  const copy = (list) => list.map(({ brand, version }) => Object.freeze({ brand, version }));
  const brands = Object.freeze(copy(data.brands));
  const describe = Object.getOwnPropertyDescriptor(proto, "brands");
  Object.defineProperty(proto, "brands", { configurable: true, enumerable: describe?.enumerable ?? true, get() { return brands; } });
  const high = proto.getHighEntropyValues;
  if (typeof high === "function") {
    Object.defineProperty(proto, "getHighEntropyValues", { configurable: true, writable: true, enumerable: false,
      value: async function getHighEntropyValues(hints) {
        const values = await high.call(this, hints);
        if (values && "brands" in values) values.brands = copy(data.brands);
        if (values && "fullVersionList" in values) values.fullVersionList = copy(data.fullVersionList);
        return values;
      } });
  }
  const json = proto.toJSON;
  if (typeof json === "function") {
    Object.defineProperty(proto, "toJSON", { configurable: true, writable: true, enumerable: false,
      value: function toJSON() { return { ...json.call(this), brands: copy(data.brands) }; } });
  }
}

module.exports = { brandsFrom, installBrands };

let electron = null;
try { electron = require("electron"); } catch { /* not in a renderer */ }
const data = brandsFrom(globalThis.process?.argv);
if (data && typeof electron?.contextBridge?.executeInMainWorld === "function") {
  electron.contextBridge.executeInMainWorld({ func: installBrands, args: [data] });
}
