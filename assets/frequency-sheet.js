document.addEventListener("DOMContentLoaded", () => {
  const printButton = document.querySelector("[data-print-sheet]");
  if (!printButton) {
    return;
  }
  printButton.addEventListener("click", () => window.print());
});
