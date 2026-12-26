// A câmera é simulada. Nenhum dispositivo do computador é aberto.
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);

function setup(t) {
  const node = () => ({
    addEventListener(name, fn) { this[name] = fn; },
    setAttribute() {}, removeAttribute() {}, getAttribute() { return null; }
  });
  const section = { ...node(), open: true };
  const elements = new Map();
  const widget = {
    closest: () => section,
    querySelector(key) {
      if (!elements.has(key)) elements.set(key, node());
      return elements.get(key);
    }
  };
  let grant;
  const request = () => new Promise(resolve => { grant = resolve; });
  const original = Object.getOwnPropertyDescriptor(globalThis, "navigator");
  Object.defineProperty(globalThis, "navigator", { configurable: true, value: { mediaDevices: { getUserMedia: request } } });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "navigator", original);
    else delete globalThis.navigator;
    delete globalThis.window;
    delete globalThis.document;
  });
  globalThis.window = node();
  globalThis.document = { ...node(), hidden: false, querySelectorAll: () => [widget] };
  const path = require.resolve("../assets/patient-photo.js");
  delete require.cache[path];
  require(path);
  const stop = t.mock.fn();
  return {
    start: () => widget.querySelector("[data-photo-start]").click(),
    grant: async () => { grant({ getTracks: () => [{stop}] }); await Promise.resolve(); },
    close: () => { section.open = false; section.toggle?.(); },
    video: widget.querySelector("[data-photo-video]"), stop, section
  };
}

test("recolher a foto encerra a câmera e solta o vídeo", async t => {
  const photo = setup(t);
  photo.start();
  await photo.grant();
  assert.ok(photo.video.srcObject);
  photo.close();
  assert.equal(photo.stop.mock.callCount(), 1);
  assert.equal(photo.video.srcObject, null);
});

test("a permissão atrasada não reativa a câmera", async t => {
  const photo = setup(t);
  photo.start();
  photo.close();
  photo.section.open = true;
  await photo.grant();
  assert.equal(photo.stop.mock.callCount(), 1);
  assert.ok(!photo.video.srcObject);
});

test("ocultar a página libera a câmera", async t => {
  const photo = setup(t);
  photo.start();
  await photo.grant();
  document.hidden = true;
  document.visibilitychange?.();
  assert.equal(photo.stop.mock.callCount(), 1);
  assert.equal(photo.video.srcObject, null);
});
