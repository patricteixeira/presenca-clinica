(() => {
  "use strict";
  if (window.isSecureContext && typeof window.fetch === "function" &&
      typeof window.BroadcastChannel === "function" && window.crypto?.subtle) return;
  const warning = document.createElement("div");
  warning.className = "banner error";
  warning.setAttribute("role", "alert");
  warning.textContent = "Use um navegador atualizado em conexão segura. Alguns controles de sessão podem ficar indisponíveis.";
  document.body.prepend(warning);
})();
