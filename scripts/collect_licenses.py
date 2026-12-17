"""Gera packaging/licenses/THIRD_PARTY_LICENSES.txt a partir do ambiente virtual.

Resolve recursivamente as dependências de execução declaradas no pyproject.toml, lista
versão e licença de cada distribuição e anexa os textos de licença distribuídos pelos
próprios pacotes, além dos textos completos LGPL-2.1, LGPL-3.0 e GPL-3.0 e da licença do
runtime Python embutido.

Uso:  .venv\\Scripts\\python scripts\\collect_licenses.py
"""

from __future__ import annotations

import re
import sys
import tomllib
from datetime import date
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packaging" / "licenses" / "THIRD_PARTY_LICENSES.txt"

# Componentes nativos embutidos que não são distribuições Python
NATIVE = [
    ("Qt 6 (via PySide6)", "6.x", "LGPL-3.0-only",
     "Bibliotecas Qt dinâmicas em _internal/PySide6. Código-fonte: https://download.qt.io/"),
    ("libusb-1.0.dll (via libusb-package)", "1.0.x", "LGPL-2.1-or-later",
     "Biblioteca dinâmica substituível. Código-fonte: https://github.com/libusb/libusb"),
    ("Python runtime (CPython)", sys.version.split()[0], "PSF-2.0", "Interpretador embutido pelo PyInstaller"),
]

# Excluídos do pacote pelo spec do PyInstaller (não embutidos)
SKIP = {"pip", "setuptools", "wheel", "pyside6-webengine", "pyside6-pdf"}


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_name(req: str) -> str | None:
    if ";" in req:
        spec, marker = req.split(";", 1)
        if "extra" in marker:
            return None
        if "sys_platform" in marker and "win32" not in marker and "!=" not in marker:
            return None
        req = spec
    m = re.match(r"\s*([A-Za-z0-9_.\-]+)", req)
    return m.group(1) if m else None


def runtime_distributions() -> list[metadata.Distribution]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pending = [_requirement_name(r) for r in data["project"]["dependencies"]]
    seen: dict[str, metadata.Distribution] = {}
    while pending:
        name = pending.pop()
        if not name or _norm(name) in seen or _norm(name) in SKIP:
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        seen[_norm(name)] = dist
        for req in dist.requires or []:
            pending.append(_requirement_name(req))
    return sorted(seen.values(), key=lambda d: d.metadata["Name"].lower())


def license_of(dist: metadata.Distribution) -> str:
    md = dist.metadata
    if md.get("License-Expression"):
        return md["License-Expression"]
    lic = (md.get("License") or "").strip()
    if lic and len(lic) < 60 and "\n" not in lic:
        return lic
    classifiers = [c.split("::")[-1].strip() for c in md.get_all("Classifier") or [] if c.startswith("License ::")]
    if classifiers:
        return " / ".join(classifiers)
    return lic.splitlines()[0][:60] if lic else "ver texto abaixo"


def license_files(dist: metadata.Distribution) -> list[tuple[str, str]]:
    out = []
    for f in dist.files or []:
        name = str(f)
        upper = Path(name).name.upper()
        if not any(k in upper for k in ("LICEN", "COPYING", "NOTICE")) or name.endswith((".py", ".pyc")):
            continue
        try:
            text = Path(dist.locate_file(f)).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            out.append((name, text))
    return out


def _extract(path: Path, start: str, end: str | None = None) -> str:
    text = path.read_text(encoding="utf-8", errors="replace")
    i = text.find(start)
    if i < 0:
        return ""
    j = text.find(end, i) if end else -1
    return text[i: j + len(end)] if j >= 0 else text[i:]


def main() -> int:
    dists = runtime_distributions()
    site = Path(metadata.distribution("python-can").locate_file(""))
    lines: list[str] = []
    w = lines.append
    w("CANBUS Studio — Licenças de componentes de terceiros")
    w("=" * 72)
    w(f"Gerado em {date.today():%d/%m/%Y} por scripts/collect_licenses.py")
    w("")
    w("O CANBUS Studio é distribuído em modo PyInstaller 'onedir': todas as bibliotecas de")
    w("terceiros permanecem como arquivos separados na pasta _internal/ e podem ser substituídas")
    w("por versões modificadas, conforme exigido pela LGPL. Os textos completos das licenças")
    w("GNU LGPL-2.1, LGPL-3.0 e GPL-3.0 estão reproduzidos ao final deste arquivo.")
    w("")
    w("Drivers e DLLs proprietárias de fabricantes (PEAK-System, Kvaser, Vector, HMS/IXXAT)")
    w("NÃO são redistribuídos; devem ser instalados pelo usuário a partir do site do fabricante.")
    w("")
    w("INVENTÁRIO")
    w("-" * 72)
    w(f"{'Componente':34s} {'Versão':12s} Licença")
    for name, ver, lic, _note in NATIVE:
        w(f"{name[:34]:34s} {ver[:12]:12s} {lic}")
    for d in dists:
        w(f"{d.metadata['Name'][:34]:34s} {d.version[:12]:12s} {license_of(d)}")
    w("")
    for name, _ver, _lic, note in NATIVE:
        w(f"* {name}: {note}")
    w("")
    w("")
    w("TEXTOS DE LICENÇA DOS PACOTES")
    w("=" * 72)
    for d in dists:
        files = license_files(d)
        w("")
        w("-" * 72)
        w(f"{d.metadata['Name']} {d.version} — {license_of(d)}")
        home = d.metadata.get("Home-page") or next(
            (u.split(",", 1)[1].strip() for u in d.metadata.get_all("Project-URL") or []), "")
        if home:
            w(f"Projeto: {home}")
        w("-" * 72)
        if not files:
            w("(o pacote não inclui arquivo de licença; licença declarada nos metadados acima)")
        for fname, text in files:
            w(f"[{fname}]")
            w(text)
            w("")

    w("")
    w("=" * 72)
    w("PYTHON SOFTWARE FOUNDATION LICENSE (runtime embutido)")
    w("=" * 72)
    py_lic = Path(sys.base_prefix) / "LICENSE.txt"
    w(py_lic.read_text(encoding="utf-8", errors="replace").strip() if py_lic.is_file()
      else "Consulte https://docs.python.org/3/license.html")

    texts = [
        ("GNU LESSER GENERAL PUBLIC LICENSE — Version 2.1",
         _extract(site / "candle_api-0.0.12.dist-info" / "licenses" / "LICENSE", "GNU LESSER GENERAL PUBLIC LICENSE")),
        ("GNU LESSER GENERAL PUBLIC LICENSE — Version 3",
         _extract(site / "python_can-4.6.1.dist-info" / "licenses" / "LICENSE.txt",
                  "GNU LESSER GENERAL PUBLIC LICENSE")),
        ("GNU GENERAL PUBLIC LICENSE — Version 3",
         _extract(site / "numpy-2.5.5.dist-info" / "licenses" / "LICENSE.txt", "GNU GENERAL PUBLIC LICENSE",
                  "<https://www.gnu.org/licenses/why-not-lgpl.html>.")),
    ]
    for title, body in texts:
        w("")
        w("=" * 72)
        w(title)
        w("=" * 72)
        w(body.strip() or "Consulte https://www.gnu.org/licenses/")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{OUT} — {len(dists)} distribuições, {OUT.stat().st_size / 1024:.0f} KiB")
    missing = [t for t, b in texts if not b.strip()]
    if missing:
        print("AVISO: textos não encontrados:", ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
