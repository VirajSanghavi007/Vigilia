type Cell = string | number | boolean | null | undefined | object;

function cell(value: Cell): string {
  if (value === null || value === undefined) return "";
  const text = typeof value === "object" ? JSON.stringify(value) : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function toCsv(rows: object[]): string {
  if (rows.length === 0) return "";
  const headers = Object.keys(rows[0]);
  const lines = rows.map((row) => headers.map((h) => cell((row as Record<string, Cell>)[h])).join(","));
  return [headers.join(","), ...lines].join("\r\n");
}

export function csvName(stem: string, now: Date = new Date()): string {
  return `vigilia-${stem}-${now.toISOString().slice(0, 10)}.csv`;
}

export function downloadCsv(stem: string, rows: object[]): string {
  const name = csvName(stem);
  const url = URL.createObjectURL(new Blob([toCsv(rows)], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
  return name;
}
