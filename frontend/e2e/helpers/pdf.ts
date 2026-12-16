/**
 * A minimal one-page PDF with a correct xref table and startxref offset.
 *
 * The backend validates upload content (issue #1514): a PDF pypdf cannot open
 * is rejected with 400, and pypdf refuses files without `startxref`.
 */
export function buildMinimalPdf(): Buffer<ArrayBuffer> {
  const objects = [
    "<</Type/Catalog/Pages 2 0 R>>",
    "<</Type/Pages/Kids[3 0 R]/Count 1>>",
    "<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>",
  ];
  let body = "%PDF-1.4\n";
  const offsets: number[] = [];
  objects.forEach((obj, index) => {
    offsets.push(body.length);
    body += `${index + 1} 0 obj${obj}endobj\n`;
  });
  const xrefOffset = body.length;
  const xrefEntries = offsets
    .map((offset) => `${String(offset).padStart(10, "0")} 00000 n \n`)
    .join("");
  body +=
    `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${xrefEntries}` +
    `trailer<</Size ${objects.length + 1}/Root 1 0 R>>\n` +
    `startxref\n${xrefOffset}\n%%EOF\n`;
  return Buffer.from(body, "latin1");
}
