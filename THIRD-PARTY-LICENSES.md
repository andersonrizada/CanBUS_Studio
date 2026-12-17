# Licenças de terceiros — CANBUS Studio

> Arquivo gerado por `scripts/collect_licenses.py` a partir do ambiente de build. Não edite à mão: rode `.venv\Scripts\python scripts\collect_licenses.py` após alterar dependências.
>
> Última geração: 17/12/2026.

O **CANBUS Studio** é licenciado sob a **GNU General Public License v3.0 ou posterior** (GPL-3.0-or-later) — veja [LICENSE](LICENSE). Todas as dependências abaixo têm licenças compatíveis com a GPLv3 (permissivas, LGPL ou PSF).

## Obrigações ao distribuir o CANBUS Studio

- **GPL-3.0-or-later (o próprio programa):** acompanhar o binário do código-fonte correspondente ou de uma oferta/link para ele (o repositório público atende); manter o texto da licença e os avisos de copyright; versões modificadas também devem ser GPL e trazer a indicação das mudanças.
- **Bibliotecas LGPL (Qt/PySide6, python-can, asammdf, candle, libusb):** o build usa PyInstaller em modo `onedir`, mantendo as DLLs/módulos como arquivos separados e substituíveis em `_internal/`.
- **Textos completos:** `packaging/licenses/THIRD_PARTY_LICENSES.txt` vai na pasta `licenses/` do pacote portátil e do instalador.
- **Drivers de fabricantes** (PEAK-System, Kvaser, Vector, HMS/IXXAT) **não** são redistribuídos: o usuário os instala a partir do site de cada fabricante, sob os termos deles.

## Obrigações por tipo de licença

A coluna *Obrigações* das tabelas abaixo resume cada caso; o texto completo está aqui.

| Tipo | O que cumprir na distribuição |
|---|---|
| **LGPL** | Distribuir como biblioteca dinâmica substituível (modo onedir, pasta `_internal/`); incluir o texto da licença; disponibilizar o código-fonte da biblioteca (e de modificações, se houver); permitir engenharia reversa para depurar modificações. |
| **Apache** | Incluir a licença e o arquivo NOTICE (se existir); preservar avisos de copyright; indicar arquivos modificados. |
| **BSD-3** | Preservar aviso de copyright, condições e isenção de garantia na documentação; não usar o nome dos autores para promover o produto. |
| **BSD-2** | Preservar aviso de copyright, condições e isenção de garantia na documentação. |
| **MIT** | Incluir o aviso de copyright e o texto da licença em todas as cópias. |
| **PSF** | Incluir o aviso de copyright e o texto da licença PSF; indicar modificações. |
| **Nenhuma** | Sem obrigações (domínio público/0BSD); aviso mantido por cortesia. |

## Componentes nativos embutidos

| Componente | Versão | Licença | Projeto | Obrigações |
|---|---|---|---|---|
| Qt 6 (via PySide6) | 6.12.1 | `LGPL-3.0-only` | [www.qt.io](https://www.qt.io/) | LGPL: biblioteca substituível + licença + fonte |
| libusb-1.0.dll (via libusb-package) | 1.0.x | `LGPL-2.1-or-later` | [github.com/libusb/libusb](https://github.com/libusb/libusb) | LGPL: biblioteca substituível + licença + fonte |
| Python runtime (CPython) | 3.12.16 | `PSF-2.0` | [www.python.org](https://www.python.org/) | PSF: aviso + licença PSF |

## Dependências Python (51)

*Tipo*: **direta** = declarada em `pyproject.toml`; *transitiva* = exigida por outra dependência.

| Dependência | Versão | Tipo | Licença | Projeto | Obrigações |
|---|---|---|---|---|---|
| annotated-types | 0.8.0 | transitiva | `MIT` | [github.com/annotated-types/annotated-types](https://github.com/annotated-types/annotated-types) | MIT: aviso de copyright + licença |
| argparse-addons | 0.12.0 | transitiva | `MIT` | [github.com/eerimoq/argparse_addons](https://github.com/eerimoq/argparse_addons) | MIT: aviso de copyright + licença |
| asammdf | 8.8.35 | **direta** | `LGPL-3.0-or-later` | [github.com/danielhrisca/asammdf](https://github.com/danielhrisca/asammdf) | LGPL: biblioteca substituível + licença + fonte |
| attrs | 26.1.0 | transitiva | `MIT` | [github.com/python-attrs/attrs](https://github.com/python-attrs/attrs) | MIT: aviso de copyright + licença |
| bitstruct | 8.24.0 | transitiva | `MIT` | [github.com/eerimoq/bitstruct](https://github.com/eerimoq/bitstruct) | MIT: aviso de copyright + licença |
| can-isotp | 2.0.7 | **direta** | `MIT` | [github.com/pylessard/python-can-isotp](https://github.com/pylessard/python-can-isotp) | MIT: aviso de copyright + licença |
| canalystii | 0.1 | **direta** | `BSD-3-Clause` | [github.com/projectgus/python-canalystii](https://github.com/projectgus/python-canalystii) | BSD-3: aviso de copyright, sem endosso |
| candle_api | 0.0.12 | transitiva | `LGPL-2.1` | [github.com/BIRLab/candle_api](https://github.com/BIRLab/candle_api) | LGPL: biblioteca substituível + licença + fonte |
| canmatrix | 1.2 | transitiva | `BSD-2-Clause` | [github.com/ebroecker/canmatrix](http://github.com/ebroecker/canmatrix) | BSD-2: aviso de copyright |
| cantools | 46.0.0 | **direta** | `MIT` | [github.com/cantools/cantools](https://github.com/cantools/cantools) | MIT: aviso de copyright + licença |
| chardet | 7.7.0 | transitiva | `0BSD` | [github.com/chardet/chardet](https://github.com/chardet/chardet) | Nenhuma |
| click | 8.5.1 | transitiva | `BSD-3-Clause` | [github.com/pallets/click](https://github.com/pallets/click/) | BSD-3: aviso de copyright, sem endosso |
| colorama | 0.4.6 | transitiva | `BSD-3-Clause` | [github.com/tartley/colorama](https://github.com/tartley/colorama) | BSD-3: aviso de copyright, sem endosso |
| crccheck | 1.3.1 | transitiva | `MIT` | [github.com/MartinScharrer/crccheck](https://github.com/MartinScharrer/crccheck) | MIT: aviso de copyright + licença |
| deflate | 0.9.0 | transitiva | `MIT` | [github.com/dcwatson/deflate](https://github.com/dcwatson/deflate) | MIT: aviso de copyright + licença |
| gs-usb | 0.3.1 | **direta** | `MIT` | [github.com/jxltom/gs_usb](https://github.com/jxltom/gs_usb) | MIT: aviso de copyright + licença |
| importlib_resources | 7.1.0 | transitiva | `Apache-2.0` | [github.com/python/importlib_resources](https://github.com/python/importlib_resources) | Apache: licença + NOTICE + marcar mudanças |
| isal | 1.9.1 | transitiva | `PSF-2.0` | [github.com/pycompression/python-isal](https://github.com/pycompression/python-isal) | PSF: aviso + licença PSF |
| libusb-package | 1.0.30.1 | **direta** | `Apache-2.0` | [github.com/pyocd/libusb-package](https://github.com/pyocd/libusb-package) | Apache: licença + NOTICE + marcar mudanças |
| lxml | 6.2.1 | transitiva | `BSD-3-Clause` | [github.com/lxml/lxml](https://github.com/lxml/lxml) | BSD-3: aviso de copyright, sem endosso |
| lz4 | 4.4.5 | transitiva | `BSD-3-Clause` | [github.com/python-lz4/python-lz4](https://github.com/python-lz4/python-lz4) | BSD-3: aviso de copyright, sem endosso |
| msgpack | 1.2.4 | **direta** | `Apache-2.0` | [github.com/msgpack/msgpack-python](https://github.com/msgpack/msgpack-python/) | Apache: licença + NOTICE + marcar mudanças |
| numexpr | 2.14.2 | transitiva | `MIT` | [github.com/pydata/numexpr](https://github.com/pydata/numexpr) | MIT: aviso de copyright + licença |
| numpy | 2.5.5 | **direta** | `BSD-3-Clause` | [github.com/numpy/numpy](https://github.com/numpy/numpy) | BSD-3: aviso de copyright, sem endosso |
| packaging | 26.4 | transitiva | `Apache-2.0 OR BSD-2-Clause` | [github.com/pypa/packaging](https://github.com/pypa/packaging) | Apache: licença + NOTICE + marcar mudanças |
| pandas | 3.1.2 | transitiva | `BSD-3-Clause` | [github.com/pandas-dev/pandas](https://github.com/pandas-dev/pandas) | BSD-3: aviso de copyright, sem endosso |
| pillow | 13.0.0 | **direta** | `MIT-CMU` | [github.com/python-pillow/Pillow](https://github.com/python-pillow/Pillow) | MIT: aviso de copyright + licença |
| psutil | 7.2.2 | **direta** | `BSD-3-Clause` | [github.com/giampaolo/psutil](https://github.com/giampaolo/psutil) | BSD-3: aviso de copyright, sem endosso |
| pydantic | 2.14.4 | **direta** | `MIT` | [github.com/pydantic/pydantic](https://github.com/pydantic/pydantic) | MIT: aviso de copyright + licença |
| pydantic_core | 2.50.5 | transitiva | `MIT` | [github.com/pydantic/pydantic/tree/main/pydantic-core](https://github.com/pydantic/pydantic/tree/main/pydantic-core) | MIT: aviso de copyright + licença |
| pyqtgraph | 0.14.0 | **direta** | `MIT` | [github.com/pyqtgraph/pyqtgraph](https://github.com/pyqtgraph/pyqtgraph) | MIT: aviso de copyright + licença |
| pyserial | 3.5 | **direta** | `BSD-2-Clause` | [github.com/pyserial/pyserial](https://github.com/pyserial/pyserial) | BSD-2: aviso de copyright |
| PySide6 | 6.12.1 | **direta** | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | [code.qt.io/cgit/pyside/pyside-setup.git](https://code.qt.io/cgit/pyside/pyside-setup.git/) | LGPL: biblioteca substituível + licença + fonte |
| PySide6_Addons | 6.12.1 | transitiva | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | [code.qt.io/cgit/pyside/pyside-setup.git](https://code.qt.io/cgit/pyside/pyside-setup.git/) | LGPL: biblioteca substituível + licença + fonte |
| PySide6_Essentials | 6.12.1 | transitiva | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | [code.qt.io/cgit/pyside/pyside-setup.git](https://code.qt.io/cgit/pyside/pyside-setup.git/) | LGPL: biblioteca substituível + licença + fonte |
| python-can | 4.6.1 | **direta** | `LGPL-3.0-only` | [github.com/hardbyte/python-can](https://github.com/hardbyte/python-can) | LGPL: biblioteca substituível + licença + fonte |
| python-can-candle | 1.2.4 | **direta** | `LGPL-2.1` | [github.com/chinaheyu/python-can-candle](https://github.com/chinaheyu/python-can-candle) | LGPL: biblioteca substituível + licença + fonte |
| python-dateutil | 4.0.0 | transitiva | `BSD-3-Clause` | [github.com/dateutil/dateutil](https://github.com/dateutil/dateutil) | BSD-3: aviso de copyright, sem endosso |
| pyusb | 1.3.1 | **direta** | `BSD-3-Clause` | [github.com/pyusb/pyusb](https://github.com/pyusb/pyusb) | BSD-3: aviso de copyright, sem endosso |
| pywin32 | 312 | **direta** | `PSF-2.0 (adodbapi: LGPL-2.1)` | [github.com/mhammond/pywin32](https://github.com/mhammond/pywin32) | LGPL: biblioteca substituível + licença + fonte; PSF: aviso + licença PSF |
| QtAwesome | 1.4.2 | **direta** | `MIT` | [github.com/spyder-ide/qtawesome](https://github.com/spyder-ide/qtawesome) | MIT: aviso de copyright + licença |
| QtPy | 2.4.3 | transitiva | `MIT` | [github.com/spyder-ide/qtpy](https://github.com/spyder-ide/qtpy) | MIT: aviso de copyright + licença |
| shiboken6 | 6.12.1 | transitiva | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` | [code.qt.io/cgit/pyside/pyside-setup.git](https://code.qt.io/cgit/pyside/pyside-setup.git/) | LGPL: biblioteca substituível + licença + fonte |
| textparser | 0.26.2 | transitiva | `MIT` | [github.com/cantools/textparser](https://github.com/cantools/textparser) | MIT: aviso de copyright + licença |
| typing-inspection | 0.4.5 | transitiva | `MIT` | [github.com/pydantic/typing-inspection](https://github.com/pydantic/typing-inspection) | MIT: aviso de copyright + licença |
| typing_extensions | 4.16.0 | transitiva | `PSF-2.0` | [github.com/python/typing_extensions](https://github.com/python/typing_extensions) | PSF: aviso + licença PSF |
| tzdata | 2026.6 | transitiva | `Apache-2.0` | [github.com/python/tzdata](https://github.com/python/tzdata) | Apache: licença + NOTICE + marcar mudanças |
| udsoncan | 1.26.1 | **direta** | `MIT` | [github.com/pylessard/python-udsoncan](https://github.com/pylessard/python-udsoncan) | MIT: aviso de copyright + licença |
| uptime | 3.0.1 | **direta** | `BSD-2-Clause` | [github.com/Cairnarvon/uptime](https://github.com/Cairnarvon/uptime) | BSD-2: aviso de copyright |
| wrapt | 1.17.3 | transitiva | `BSD-2-Clause` | [github.com/GrahamDumpleton/wrapt](https://github.com/GrahamDumpleton/wrapt) | BSD-2: aviso de copyright |
| zstd | 1.5.7.2 | transitiva | `BSD-2-Clause` | [github.com/sergey-dryabzhinsky/python-zstd](https://github.com/sergey-dryabzhinsky/python-zstd) | BSD-2: aviso de copyright |

## Ferramentas de build (não redistribuídas)

PyInstaller (GPL-2.0-or-later com exceção de bootloader, que permite distribuir o executável gerado sob qualquer licença), Inno Setup (licença própria, permite uso comercial), pytest, pytest-qt e ruff são usados apenas para construir e testar e não fazem parte do pacote.
