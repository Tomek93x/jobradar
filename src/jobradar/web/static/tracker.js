// Drag and drop between kanban columns; the arrow buttons do the same without JS.
(() => {
  let dragged = null;
  document.addEventListener("dragstart", (e) => {
    dragged = e.target.closest?.(".board-card");
    if (dragged) e.dataTransfer.effectAllowed = "move";
  });
  document.addEventListener("dragover", (e) => {
    if (dragged && e.target.closest?.(".board-column")) e.preventDefault();
  });
  document.addEventListener("drop", (e) => {
    const column = e.target.closest?.(".board-column");
    if (!dragged || !column) return;
    e.preventDefault();
    htmx.ajax("POST", dragged.dataset.statusUrl, {
      target: "#board", swap: "outerHTML", values: { status: column.dataset.status },
    });
    dragged = null;
  });
  document.addEventListener("dragend", () => { dragged = null; });
})();
