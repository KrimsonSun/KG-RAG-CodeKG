// Stage the package's Python source into vscode-extension/python/src so that
// `vsce package`/`vsce publish` bundles a self-contained runtime. Run
// automatically via the `vscode:prepublish` npm script. Safe to run repeatedly.
const fs = require("fs");
const path = require("path");

const srcRoot = path.join(__dirname, "..", "..", "src", "adaptive_kg");
const destRoot = path.join(__dirname, "..", "python", "src", "adaptive_kg");

function copyDir(src, dest) {
  fs.mkdirSync(dest, { recursive: true });
  for (const entry of fs.readdirSync(src, { withFileTypes: true })) {
    if (entry.name === "__pycache__") continue;
    const from = path.join(src, entry.name);
    const to = path.join(dest, entry.name);
    if (entry.isDirectory()) {
      copyDir(from, to);
    } else if (entry.isFile() && !entry.name.endsWith(".pyc")) {
      fs.copyFileSync(from, to);
    }
  }
}

if (!fs.existsSync(srcRoot)) {
  console.error(`stage-python: source not found at ${srcRoot}`);
  process.exit(1);
}
fs.rmSync(destRoot, { recursive: true, force: true });
copyDir(srcRoot, destRoot);
console.log(`stage-python: staged ${srcRoot} -> ${destRoot}`);
