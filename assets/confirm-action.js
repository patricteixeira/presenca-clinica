// Confirmação de ações destrutivas compatível com a CSP (script-src 'self').
//
// Handlers inline (onsubmit="return confirm(...)") são bloqueados pela CSP do
// sistema — o formulário submeteria SEM confirmação. Este script implementa o
// mesmo comportamento de forma declarativa: qualquer <form data-confirm="...">
// só submete depois que o operador confirmar o texto do atributo.
(function () {
  "use strict";

  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || !form.hasAttribute || !form.hasAttribute("data-confirm")) {
      return;
    }
    var message = form.getAttribute("data-confirm") || "Confirmar esta ação?";
    if (!window.confirm(message)) {
      event.preventDefault();
    }
  });
})();
