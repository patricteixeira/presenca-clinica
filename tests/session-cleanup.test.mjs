// Testes sem rede nem perfil de navegador. Simulam suspensão e restauração da página.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);

async function page(mode) {
  const listeners = {};
  const listen = (name, handler) => { listeners[name] = handler; };
  const removed = [];
  const redirects = [];
  const dataset = { idle: "10", expiry: new Date(Date.now() + 3600000).toISOString() };
  globalThis.document = {
    title: "Dados da consulta", currentScript: { dataset }, visibilityState: "visible",
    body: { replaceChildren: () => removed.push(true) }, addEventListener: listen,
  };
  globalThis.window = {
    location: { replace: url => redirects.push(url), reload: () => redirects.push("reload") },
    addEventListener: listen,
  };
  if (mode === "blocked") {
    window.BroadcastChannel = globalThis.BroadcastChannel = class { constructor() { throw Error("Indisponível"); } };
  }
  const path = require.resolve("../app/static/session-cleanup.js");
  delete require.cache[path];
  require(path);
  return { listeners, removed, redirects };
}

test("a restauração limpa dados antes de tentar recarregar", async t => {
  t.mock.method(globalThis, "setTimeout", () => 1);
  const { listeners, removed, redirects } = await page("restore");
  listeners.pageshow({ persisted: true });
  assert.ok(removed.length);
  assert.equal(document.title, "");
  assert.deepEqual(redirects, ["reload"]);
});

test("retomar aba expirada sem conexão ou canal de mensagens", async t => {
  t.mock.method(globalThis, "setTimeout", () => 1);
  const { listeners, removed, redirects } = await page("blocked");
  const later = Date.now() + 610000;
  t.mock.method(Date, "now", () => later);
  listeners.visibilitychange();
  assert.ok(removed.length);
  assert.equal(document.title, "");
  assert.deepEqual(redirects, ["/login"]);
});
