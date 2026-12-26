// A limpeza não depende da disponibilidade da rede nem do retorno do servidor.
(() => {
  const { idle, expiry } = document.currentScript.dataset;
  const until = Math.min(Date.now() + Number(idle) * 60000, Date.parse(expiry));
  let closed = false;
  let channel;
  try {
    if ("BroadcastChannel" in window) channel = new BroadcastChannel("presenca-session");
  } catch {
    // O navegador pode restringir mensagens entre abas. O prazo local continua valendo.
  }
  const clear = () => {
    closed = true;
    document.title = "";
    document.body.replaceChildren();
    channel?.close();
  };
  const leave = () => {
    if (closed) return;
    clear();
    window.location.replace("/login");
  };
  const expired = () => !Number.isFinite(until) || Date.now() >= until;
  const resume = () => {
    if (expired()) leave();
  };
  const check = async () => {
    if (closed) return;
    if (expired()) return leave();
    const token = document.querySelector('form[action="/logout"] input[name="csrf_token"]');
    if (!token) return;
    try {
      const response = await fetch("/session/status", {
        headers: { "X-Session-Check": token.value }, redirect: "error", cache: "no-store",
        signal: AbortSignal.timeout(5000),
      });
      if (response.status !== 204) return leave();
    } catch {
      return leave();
    }
    if (!closed) setTimeout(check, 30000);
  };
  if (channel) channel.onmessage = leave;
  window.addEventListener("pagehide", clear);
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return resume();
    clear();
    window.location.reload();
  });
  document.addEventListener("visibilitychange", resume);
  document.addEventListener("submit", event => {
    if (event.target.getAttribute("action") !== "/logout") return;
    channel?.postMessage("logout");
    // O navegador monta o corpo do POST antes da limpeza da página.
    setTimeout(clear, 0);
  });
  if (expired()) return leave();
  setTimeout(leave, until - Date.now());
  setTimeout(check, 30000);
})();
