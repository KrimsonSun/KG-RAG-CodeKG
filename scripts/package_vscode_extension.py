"""Package the VS Code extension into a VSIX without npm or vsce.

This is a tiny offline packager for local beta testing. It writes the standard
VSIX zip layout expected by VS Code:

- extension.vsixmanifest
- [Content_Types].xml
- extension/package.json
- extension/extension.js
- extension/README.md
- extension/python/src/adaptive_kg/...
"""

from __future__ import annotations

import argparse
import html
import json
import zipfile
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--extension-dir", type=Path, default=Path("vscode-extension"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()

    extension_dir = args.extension_dir.resolve()
    package = json.loads((extension_dir / "package.json").read_text(encoding="utf-8"))
    out_path = (args.out or Path(f"dist/{package['name']}-{package['version']}.vsix")).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    manifest = _vsix_manifest(package)
    content_types = _content_types()
    files = [
        ("extension/package.json", extension_dir / "package.json"),
        ("extension/extension.js", extension_dir / "extension.js"),
        ("extension/README.md", extension_dir / "README.md"),
    ]
    license_path = extension_dir / "LICENSE"
    if license_path.exists():
        files.append(("extension/LICENSE.txt", license_path))
    source_dir = extension_dir.parent / "src" / "adaptive_kg"
    if source_dir.exists():
        for file_path in sorted(source_dir.rglob("*.py")):
            files.append((
                f"extension/python/src/adaptive_kg/{file_path.relative_to(source_dir)}",
                file_path,
            ))
    resources_dir = extension_dir / "resources"
    if resources_dir.exists():
        for file_path in sorted(resources_dir.rglob("*")):
            if file_path.is_file():
                files.append((f"extension/resources/{file_path.relative_to(resources_dir)}", file_path))

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("extension.vsixmanifest", manifest)
        zf.writestr("[Content_Types].xml", content_types)
        for archive_name, file_path in files:
            zf.write(file_path, archive_name)

    print(out_path)
    return 0


def _vsix_manifest(package: dict) -> str:
    name = html.escape(package["name"])
    version = html.escape(package["version"])
    publisher = html.escape(package["publisher"])
    display_name = html.escape(package.get("displayName", package["name"]))
    description = html.escape(package.get("description", ""))
    engine = html.escape(package.get("engines", {}).get("vscode", "*"))
    categories = package.get("categories") or ["Other"]
    tags = " ".join(html.escape(str(item)) for item in categories)
    category_text = ",".join(html.escape(str(item)) for item in categories)
    return f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0"
  xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011"
  xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}" />
    <DisplayName>{display_name}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Tags>{tags}</Tags>
    <Categories>{category_text}</Categories>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}" />
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code" />
  </Installation>
  <Dependencies />
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" />
    <Asset Type="Microsoft.VisualStudio.Services.Content.Details" Path="extension/README.md" Addressable="true" />
  </Assets>
</PackageManifest>
"""


def _content_types() -> str:
    return """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="json" ContentType="application/json" />
  <Default Extension="js" ContentType="application/javascript" />
  <Default Extension="md" ContentType="text/markdown" />
  <Default Extension="py" ContentType="text/x-python" />
  <Default Extension="vsixmanifest" ContentType="text/xml" />
  <Override PartName="/extension.vsixmanifest" ContentType="text/xml" />
</Types>
"""


if __name__ == "__main__":
    raise SystemExit(main())
