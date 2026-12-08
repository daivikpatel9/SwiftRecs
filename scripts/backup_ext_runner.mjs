// Runs the browser extension's own backup code (picks-extension/src/backup.js) on files from scripts/test_backup.py,
// so SwiftRecs' backups are checked by the very parser that will read them. Needs Node (or an Electron app run as
// Node); it reads and writes only the files named on its command line.
//
//   parse <backup.js> <file>             -> prints {ok, error, counts, skipped} for the file
//   make  <backup.js> <data.json> <out>  -> writes the backup the extension makes from that data (as collect() gives it)
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const [mode, lib, a, b] = process.argv.slice(2);
const m = await import(pathToFileURL(lib).href);

if (mode === "parse") {
  const r = m.parseBackup(readFileSync(a, "utf8"));
  console.log(JSON.stringify(r.ok ? { ok: true, counts: r.counts, skipped: r.skipped, app: r.backup.meta.app } : { ok: false, error: r.error }));
} else if (mode === "make") {
  const data = JSON.parse(readFileSync(a, "utf8"));
  writeFileSync(b, m.backupText(m.makeBackup(data, { appVersion: "0.1.0", now: new Date("2026-12-08T10:00:00Z") })));
  console.log(JSON.stringify({ ok: true }));
} else {
  console.error("usage: parse <backup.js> <file> | make <backup.js> <data.json> <out>");
  process.exit(2);
}
