import { describe, expect, it } from "vitest";
import { csvName, toCsv } from "../../src/lib/csv";

describe("toCsv", () => {
  it("writes a header from the first row and one line per row", () => {
    expect(toCsv([{ id: "A-1", n: 2 }, { id: "A-2", n: 3 }])).toBe("id,n\r\nA-1,2\r\nA-2,3");
  });

  it("quotes commas, quotes and newlines, and doubles embedded quotes", () => {
    expect(toCsv([{ v: 'say "hi", then\nleave' }])).toBe('v\r\n"say ""hi"", then\nleave"');
  });

  it("leaves null and undefined empty and writes objects as JSON", () => {
    expect(toCsv([{ a: null, b: undefined, c: { k: 1 } }])).toBe('a,b,c\r\n,,"{""k"":1}"');
  });

  it("returns an empty string for no rows", () => {
    expect(toCsv([])).toBe("");
  });
});

describe("csvName", () => {
  it("prefixes the product and stamps the UTC date", () => {
    expect(csvName("rules", new Date("2026-12-15T23:30:00Z"))).toBe("vigilia-rules-2026-12-15.csv");
  });
});
