// Isolated offline adapter. Optional text OCR; never formula OCR or VLM.
import fs from 'node:fs';
import { pathToFileURL } from 'node:url';
const [modulePath, input, output, ocrMode] = process.argv.slice(2);
process.env.KORDOC_OFFLINE = '1';
const { parse } = await import(pathToFileURL(modulePath).href);
const bytes = fs.readFileSync(input);
const result = await parse(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
  { ocr: ocrMode === 'true', formulaOcr: false, removeHeaderFooter: false });
if (!result.success) process.exit(2);
const payload = {
  markdown: result.markdown,
  pages: result.pages ?? [],
  warnings: (result.warnings ?? []).map(w => typeof w === 'string' ? w : w.code).filter(Boolean),
};
fs.writeFileSync(output, JSON.stringify(payload), { mode: 0o600 });
