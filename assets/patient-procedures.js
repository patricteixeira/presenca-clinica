(function () {
  "use strict";

  function normalize(value) {
    var text = String(value || "").toLowerCase();
    if (text.normalize) {
      text = text.normalize("NFD").replace(/[\u0300-\u036f]/g, "");
    }
    return text;
  }

  function selectedCodes(input) {
    return String(input.value || "").split(",").map(function (code) {
      return code.trim();
    }).filter(Boolean);
  }

  function syncInitialSelection(input, checkboxes) {
    var selected = selectedCodes(input);
    if (!selected.length) {
      return;
    }
    checkboxes.forEach(function (checkbox) {
      checkbox.checked = selected.indexOf(checkbox.value) !== -1;
    });
  }

  function appendSelectedItem(container, item) {
    var chip = document.createElement("div");
    var code = document.createElement("strong");
    var name = document.createElement("span");
    var button = document.createElement("button");

    chip.className = "procedure-chip";
    chip.setAttribute("data-procedure-chip", item.code);
    code.textContent = item.code;
    name.textContent = item.name;
    button.type = "button";
    button.className = "ghost-button";
    button.setAttribute("data-procedure-remove", item.code);
    button.textContent = "Remover";

    chip.appendChild(code);
    chip.appendChild(name);
    chip.appendChild(button);
    container.appendChild(chip);
  }

  function render(widget, input, checkboxes, selectedContainer) {
    var selected = [];
    selectedContainer.textContent = "";

    checkboxes.forEach(function (checkbox) {
      if (!checkbox.checked) {
        return;
      }
      selected.push({
        code: checkbox.value,
        name: checkbox.getAttribute("data-procedure-name") || ""
      });
    });

    input.value = selected.map(function (item) {
      return item.code;
    }).join(",");

    if (!selected.length) {
      var empty = document.createElement("div");
      empty.className = "empty procedure-empty";
      empty.textContent = "Nenhum procedimento selecionado.";
      selectedContainer.appendChild(empty);
    } else {
      selected.forEach(function (item) {
        appendSelectedItem(selectedContainer, item);
      });
    }

  }

  function setupWidget(widget) {
    var input = widget.querySelector("[data-procedure-input]");
    var search = widget.querySelector("[data-procedure-search]");
    var selectedContainer = widget.querySelector("[data-procedure-selected]");
    var checkboxes = Array.prototype.slice.call(widget.querySelectorAll("[data-procedure-checkbox]"));
    var options = Array.prototype.slice.call(widget.querySelectorAll("[data-procedure-option]"));

    if (!input || !selectedContainer || !checkboxes.length) {
      return;
    }

    syncInitialSelection(input, checkboxes);
    render(widget, input, checkboxes, selectedContainer);

    checkboxes.forEach(function (checkbox) {
      checkbox.addEventListener("change", function () {
        render(widget, input, checkboxes, selectedContainer);
      });
    });

    selectedContainer.addEventListener("click", function (event) {
      var button = event.target.closest("[data-procedure-remove]");
      if (!button) {
        return;
      }
      var code = button.getAttribute("data-procedure-remove");
      checkboxes.forEach(function (checkbox) {
        if (checkbox.value === code) {
          checkbox.checked = false;
        }
      });
      render(widget, input, checkboxes, selectedContainer);
    });

    if (search) {
      search.addEventListener("input", function () {
        var term = normalize(search.value);
        options.forEach(function (option) {
          var text = normalize(option.getAttribute("data-search-text"));
          option.hidden = Boolean(term) && text.indexOf(term) === -1;
        });
      });
    }
  }

  document.querySelectorAll("[data-procedure-widget]").forEach(setupWidget);
}());
