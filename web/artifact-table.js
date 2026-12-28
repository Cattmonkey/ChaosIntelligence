/* One ordering contract for the IDE renderer and offline HTML. */
const ChaosArtifactTable = (() => {
  const collator = new Intl.Collator(undefined, {numeric: true});
  function next(active, column) {
    const descending = active?.column === column && active.direction === 'ascending';
    return {column, direction: descending ? 'descending' : 'ascending'};
  }

  function number(value) {
    const text = String(value).trim();
    return /^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(text) && Number.isFinite(+text)
      ? +text : null;
  }

  function ordered(rows, active, read = (row, index) => row[index]) {
    if (!active) return rows;
    const sign = active.direction === 'ascending' ? 1 : -1;
    // Empty cells stay last in either direction. Ties retain original source order.
    return rows.map(row => {
      const value = read(row, active.column);
      return {row, value, numeric: number(value)};
    }).sort((a, b) => {
      if (a.value == null || b.value == null) return Number(a.value == null) - Number(b.value == null);
      if (a.numeric !== null && b.numeric !== null) return sign * (a.numeric - b.numeric);
      if (a.numeric !== null || b.numeric !== null) return a.numeric !== null ? -sign : sign;
      return sign * collator.compare(String(a.value), String(b.value));
    }).map(item => item.row);
  }

  const originals = new WeakMap();
  function sortButton(button) {
    const table = button.closest('table'), body = table.tBodies[0], column = Number(button.dataset.sort);
    if (!originals.has(body)) originals.set(body, Array.from(body.rows));
    const active = next({column, direction:button.closest('th').getAttribute('aria-sort')}, column);
    table.tHead.querySelectorAll('button[data-sort]').forEach(control => {
      const header = control.closest('th');
      if (control === button) {
        header.setAttribute('aria-sort', active.direction);
        control.dataset.dir = active.direction === 'ascending' ? 'up' : 'down';
      } else {
        header.removeAttribute('aria-sort');
        delete control.dataset.dir;
      }
      control.setAttribute('aria-pressed', String(control === button));
    });
    const values = (row, i) => row.cells[i].hasAttribute('data-null') ? null : row.cells[i].textContent;
    for (const row of ordered(originals.get(body), active, values)) body.append(row);
  }
  return {next, ordered, sortButton};
})();
