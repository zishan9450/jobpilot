/** Same Latin-1 text PDF the worker uploads, so Quick-Finish can attach a tailored resume. */

function linesFrom(text: string): string[] {
  const lines: string[] = [];
  for (const raw of (text || "").split(/\r?\n/)) {
    let cleaned = raw.replaceAll("\t", "    ").replace(/\s+$/g, "");
    if (cleaned.startsWith("#")) cleaned = cleaned.replace(/^#+\s*/, "").trim();
    if (cleaned.length <= 90) {
      lines.push(cleaned);
      continue;
    }
    while (cleaned) {
      lines.push(cleaned.slice(0, 90));
      cleaned = cleaned.slice(90);
    }
  }
  return lines.length ? lines : [""];
}

function encodePdf(text: string): string {
  return text
    .replace(/[^\x00-\xff]/g, "?")
    .replaceAll("\\", "\\\\")
    .replaceAll("(", "\\(")
    .replaceAll(")", "\\)");
}

function pageStream(lines: string[]): string {
  const commands = ["BT", "/F1 11 Tf", "14 TL", "54 740 Td"];
  lines.forEach((line, index) => {
    const encoded = encodePdf(line);
    commands.push(index === 0 ? `(${encoded}) Tj` : `T* (${encoded}) Tj`);
  });
  commands.push("ET");
  return commands.join("\n");
}

export function markdownToPdf(text: string): Uint8Array {
  const lines = linesFrom(text);
  const pages: string[][] = [];
  for (let index = 0; index < Math.max(lines.length, 1); index += 46) {
    pages.push(lines.slice(index, index + 46));
  }
  if (!pages.length) pages.push([""]);
  const streams = pages.map(pageStream);
  const objects: string[] = [];
  const fontId = 3 + streams.length * 2;
  const pageIds = streams.map((_, index) => 3 + index * 2);
  const kids = pageIds.map((id) => `${id} 0 R`).join(" ");
  objects.push("<< /Type /Catalog /Pages 2 0 R >>");
  objects.push(`<< /Type /Pages /Count ${streams.length} /Kids [${kids}] >>`);
  streams.forEach((stream, index) => {
    const pageId = pageIds[index];
    const contentId = pageId + 1;
    objects.push(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents ${contentId} 0 R /Resources << /Font << /F1 ${fontId} 0 R >> >> >>`,
    );
    objects.push(`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`);
  });
  objects.push("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");

  let out = "%PDF-1.4\n";
  const offsets = [0];
  objects.forEach((body, index) => {
    offsets.push(out.length);
    out += `${index + 1} 0 obj\n${body}\nendobj\n`;
  });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n`;
  out += "0000000000 65535 f \n";
  for (const offset of offsets.slice(1)) {
    out += `${String(offset).padStart(10, "0")} 00000 n \n`;
  }
  out += `trailer << /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return new TextEncoder().encode(out);
}

export function safePdfFilename(name: string, fallback = "resume.pdf"): string {
  const cleaned = (name || fallback).replace(/[^\w.\-]+/g, "_").replace(/_+/g, "_");
  return cleaned.toLowerCase().endsWith(".pdf") ? cleaned : `${cleaned || "resume"}.pdf`;
}
