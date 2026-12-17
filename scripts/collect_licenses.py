# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Gera THIRD-PARTY-LICENSES.md e packaging/licenses/THIRD_PARTY_LICENSES.txt.

O .md (raiz do repositório) é o inventário legível: dependência, versão, licença, link e
obrigações de distribuição. O .txt acompanha os pacotes binários com os textos completos.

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
OUT_MD = ROOT / "THIRD-PARTY-LICENSES.md"

def _qt_version() -> str:
    try:
        return metadata.version("PySide6")
    except metadata.PackageNotFoundError:
        return "6.x"


# Componentes nativos embutidos que não são distribuições Python
NATIVE = [
    ("Qt 6 (via PySide6)", _qt_version(), "LGPL-3.0-only",
     "Bibliotecas Qt dinâmicas em _internal/PySide6. Código-fonte: https://download.qt.io/",
     "https://www.qt.io/"),
    ("libusb-1.0.dll (via libusb-package)", "1.0.x", "LGPL-2.1-or-later",
     "Biblioteca dinâmica substituível. Código-fonte: https://github.com/libusb/libusb",
     "https://github.com/libusb/libusb"),
    ("Python runtime (CPython)", sys.version.split()[0], "PSF-2.0", "Interpretador embutido pelo PyInstaller",
     "https://www.python.org/"),
]

# Correções de metadados ambíguos ou incompletos (conferidas nos arquivos de licença)
OVERRIDES = {
    "asammdf": "LGPL-3.0-or-later",
    "candle-api": "LGPL-2.1",
    "python-can-candle": "LGPL-2.1",
    "pywin32": "PSF-2.0 (adodbapi: LGPL-2.1)",
    "libusb-package": "Apache-2.0",
    "deflate": "MIT",
}

OBLIGATION_LABELS = {
    "LGPL": "LGPL: biblioteca substituível + licença + fonte",
    "Apache": "Apache: licença + NOTICE + marcar mudanças",
    "BSD-3": "BSD-3: aviso de copyright, sem endosso",
    "BSD-2": "BSD-2: aviso de copyright",
    "MIT": "MIT: aviso de copyright + licença",
    "PSF": "PSF: aviso + licença PSF",
    "PD": "Nenhuma",
}

OBLIGATIONS = {
    "LGPL": "Distribuir como biblioteca dinâmica substituível (modo onedir, pasta `_internal/`); incluir o texto "
            "da licença; disponibilizar o código-fonte da biblioteca (e de modificações, se houver); permitir "
            "engenharia reversa para depurar modificações.",
    "Apache": "Incluir a licença e o arquivo NOTICE (se existir); preservar avisos de copyright; indicar arquivos "
              "modificados.",
    "BSD-3": "Preservar aviso de copyright, condições e isenção de garantia na documentação; não usar o nome dos "
             "autores para promover o produto.",
    "BSD-2": "Preservar aviso de copyright, condições e isenção de garantia na documentação.",
    "MIT": "Incluir o aviso de copyright e o texto da licença em todas as cópias.",
    "PSF": "Incluir o aviso de copyright e o texto da licença PSF; indicar modificações.",
    "PD": "Sem obrigações (domínio público/0BSD); aviso mantido por cortesia.",
}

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


def spdx_of(dist: metadata.Distribution) -> str:
    """Identificador normalizado (SPDX quando possível) para o inventário Markdown."""
    name = _norm(dist.metadata["Name"])
    if name in OVERRIDES:
        return OVERRIDES[name]
    lic = license_of(dist)
    if lic.startswith("BSD") and lic not in ("BSD-2-Clause", "BSD-3-Clause"):
        text = " ".join(t for _f, t in license_files(dist)).lower()
        return "BSD-3-Clause" if "neither the name" in text or "names of its contributors" in text else "BSD-2-Clause"
    return {"MIT License": "MIT", "Apache 2.0": "Apache-2.0", "PSF": "PSF-2.0"}.get(lic, lic)


def obligation_keys(spdx: str) -> list[str]:
    keys: list[str] = []
    for token, key in (("LGPL", "LGPL"), ("Apache", "Apache"), ("BSD-3", "BSD-3"), ("BSD-2", "BSD-2"),
                       ("MIT", "MIT"), ("PSF", "PSF"), ("Zlib", "MIT"), ("0BSD", "PD"), ("CC0", "PD")):
        if token in spdx and key not in keys:
            keys.append(key)
    if " OR " in spdx:  # licenças alternativas: vale a primeira opção (PySide6 → LGPL-3.0)
        keys = keys[:1]
    return keys


def obligation_of(spdx: str) -> str:
    keys = obligation_keys(spdx)
    return "; ".join(OBLIGATION_LABELS[k] for k in keys) or "Ver texto da licença"


def project_url(dist: metadata.Distribution) -> str:
    urls = {}
    for u in dist.metadata.get_all("Project-URL") or []:
        label, _, url = u.partition(",")
        urls[label.strip().lower()] = url.strip()
    for key in ("source", "repository", "github", "homepage", "source code"):
        if key in urls:
            return urls[key]
    return dist.metadata.get("Home-page") or next(iter(urls.values()), "")


def direct_dependencies() -> set[str]:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return {_norm(n) for n in map(_requirement_name, data["project"]["dependencies"]) if n}


def write_markdown(dists: list[metadata.Distribution]) -> None:
    direct = direct_dependencies()
    md: list[str] = []
    w = md.append
    w("# Licenças de terceiros — CANBUS Studio")
    w("")
    w("> Arquivo gerado por `scripts/collect_licenses.py` a partir do ambiente de build. Não edite à mão: "
      "rode `.venv\\Scripts\\python scripts\\collect_licenses.py` após alterar dependências.")
    w(f">\n> Última geração: {date.today():%d/%m/%Y}.")
    w("")
    w("O **CANBUS Studio** é licenciado sob a **GNU General Public License v3.0 ou posterior** "
      "(GPL-3.0-or-later) — veja [LICENSE](LICENSE). Todas as dependências abaixo têm licenças "
      "compatíveis com a GPLv3 (permissivas, LGPL ou PSF).")
    w("")
    w("## Obrigações ao distribuir o CANBUS Studio")
    w("")
    w("- **GPL-3.0-or-later (o próprio programa):** acompanhar o binário do código-fonte correspondente "
      "ou de uma oferta/link para ele (o repositório público atende); manter o texto da licença e os "
      "avisos de copyright; versões modificadas também devem ser GPL e trazer a indicação das mudanças.")
    w("- **Bibliotecas LGPL (Qt/PySide6, python-can, asammdf, candle, libusb):** o build usa PyInstaller "
      "em modo `onedir`, mantendo as DLLs/módulos como arquivos separados e substituíveis em `_internal/`.")
    w("- **Textos completos:** `packaging/licenses/THIRD_PARTY_LICENSES.txt` vai na pasta `licenses/` do "
      "pacote portátil e do instalador.")
    w("- **Drivers de fabricantes** (PEAK-System, Kvaser, Vector, HMS/IXXAT) **não** são redistribuídos: o "
      "usuário os instala a partir do site de cada fabricante, sob os termos deles.")
    w("")
    w("## Obrigações por tipo de licença")
    w("")
    w("A coluna *Obrigações* das tabelas abaixo resume cada caso; o texto completo está aqui.")
    w("")
    w("| Tipo | O que cumprir na distribuição |")
    w("|---|---|")
    for key, label in OBLIGATION_LABELS.items():
        w(f"| **{label.split(':')[0]}** | {OBLIGATIONS[key]} |")
    w("")
    w("## Componentes nativos embutidos")
    w("")
    w("| Componente | Versão | Licença | Projeto | Obrigações |")
    w("|---|---|---|---|---|")
    for name, ver, lic, _note, url in NATIVE:
        w(f"| {name} | {ver} | `{lic}` | [{url.split('://', 1)[-1].rstrip('/')}]({url}) | {obligation_of(lic)} |")
    w("")
    w(f"## Dependências Python ({len(dists)})")
    w("")
    w("*Tipo*: **direta** = declarada em `pyproject.toml`; *transitiva* = exigida por outra dependência.")
    w("")
    w("| Dependência | Versão | Tipo | Licença | Projeto | Obrigações |")
    w("|---|---|---|---|---|---|")
    for d in dists:
        name = d.metadata["Name"]
        spdx = spdx_of(d)
        url = project_url(d)
        link = f"[{url.split('://', 1)[-1].rstrip('/')}]({url})" if url else "—"
        kind = "**direta**" if _norm(name) in direct else "transitiva"
        w(f"| {name} | {d.version} | {kind} | `{spdx}` | {link} | {obligation_of(spdx)} |")
    w("")
    w("## Ferramentas de build (não redistribuídas)")
    w("")
    w("PyInstaller (GPL-2.0-or-later com exceção de bootloader, que permite distribuir o executável "
      "gerado sob qualquer licença), Inno Setup (licença própria, permite uso comercial), pytest, "
      "pytest-qt e ruff são usados apenas para construir e testar e não fazem parte do pacote.")
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{OUT_MD} — {len(dists)} dependências")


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
    w("CANBUS Studio — Copyright (C) 2026 Anderson Dantas Duarte — GPL-3.0-or-later")
    w(f"Gerado em {date.today():%d/%m/%Y} por scripts/collect_licenses.py")
    w("")
    w("O CANBUS Studio é distribuído em modo PyInstaller 'onedir': todas as bibliotecas de")
    w("terceiros permanecem como arquivos separados na pasta _internal/ e podem ser substituídas")
    w("por versões modificadas, conforme exigido pela LGPL. Os textos completos das licenças")
    w("GNU LGPL-2.1, LGPL-3.0 e GPL-3.0 estão reproduzidos ao final deste arquivo; a GPL-3.0")
    w("também rege o próprio CANBUS Studio (arquivo LICENSE.txt).")
    w("")
    w("Drivers e DLLs proprietárias de fabricantes (PEAK-System, Kvaser, Vector, HMS/IXXAT)")
    w("NÃO são redistribuídos; devem ser instalados pelo usuário a partir do site do fabricante.")
    w("")
    w("INVENTÁRIO")
    w("-" * 72)
    w(f"{'Componente':34s} {'Versão':12s} Licença")
    for name, ver, lic, _note, _url in NATIVE:
        w(f"{name[:34]:34s} {ver[:12]:12s} {lic}")
    for d in dists:
        w(f"{d.metadata['Name'][:34]:34s} {d.version[:12]:12s} {spdx_of(d)}")
    w("")
    for name, _ver, _lic, note, _url in NATIVE:
        w(f"* {name}: {note}")
    w("")
    w("")
    w("TEXTOS DE LICENÇA DOS PACOTES")
    w("=" * 72)
    for d in dists:
        files = license_files(d)
        w("")
        w("-" * 72)
        w(f"{d.metadata['Name']} {d.version} — {spdx_of(d)}")
        home = project_url(d)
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

    write_markdown(dists)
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
