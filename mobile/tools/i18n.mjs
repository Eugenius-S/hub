// Copies the shell's texts — the mobile.* keys of the core's catalogs (../i18n/<lang>.json) — into shell/i18n.json,
// one object per language. Run before `cap copy` (npm run texts); the copy is generated, not kept in git.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const core = path.join(here, "..", "..", "i18n");
const out = path.join(here, "..", "shell", "i18n.json");

export function collect(dir) {
  const all = {};
  for (const f of fs.readdirSync(dir).filter((f) => /^[a-z]{2}(-[A-Z]{2})?\.json$/.test(f)).sort()) {
    const data = JSON.parse(fs.readFileSync(path.join(dir, f), "utf8"));
    const mine = Object.fromEntries(Object.entries(data).filter(([k]) => k.startsWith("mobile.")));
    if (Object.keys(mine).length) all[f.slice(0, -5)] = mine;
  }
  return all;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const all = collect(core);
  fs.writeFileSync(out, JSON.stringify(all) + "\n");
  console.log(`shell texts: ${Object.keys(all).join(", ")}`);
}
