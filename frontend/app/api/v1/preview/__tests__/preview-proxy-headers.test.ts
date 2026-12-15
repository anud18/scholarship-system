/**
 * Every file-preview proxy route must forward the headers the in-browser PDF viewer
 * needs. Without Content-Length the viewer mis-reads the stream (false "password
 * protected" / truncated PDFs); without Accept-Ranges it cannot range-request.
 * Content-Disposition is passed through from the backend to keep the filename.
 */
import fs from "fs";
import path from "path";

const PREVIEW_DIR = path.resolve(__dirname, "..");
const REQUIRED_HEADERS = ["Content-Type", "Content-Disposition", "Content-Length", "Accept-Ranges"];

const routeFiles = (dir: string): string[] =>
  fs.readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) return entry.name === "__tests__" ? [] : routeFiles(full);
    return entry.name === "route.ts" ? [full] : [];
  });

describe("preview proxy routes", () => {
  const routes = routeFiles(PREVIEW_DIR);

  it("finds the preview routes", () => {
    expect(routes.length).toBeGreaterThanOrEqual(6);
  });

  it.each(routes.map(file => [path.relative(PREVIEW_DIR, file), file]))(
    "%s sets the PDF-viewer headers",
    (_name, file) => {
      const source = fs.readFileSync(file, "utf8");
      const missing = REQUIRED_HEADERS.filter(header => !source.includes(`"${header}"`));
      expect(missing).toEqual([]);
    }
  );
});
