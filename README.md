<p align="center">
  <img src="Logos/Canbusstudio_logo.png" alt="CANBUS Studio" width="320">
</p>

<h1 align="center">CANBUS Studio</h1>

<p align="center">
  Plataforma desktop completa para <b>monitoramento, transmissão, gravação, replay, decodificação DBC,
  ISO-TP, diagnóstico UDS e automação</b> sobre redes <b>Classical CAN</b> e <b>CAN FD</b>.
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12%20x64-2E6FF2">
  <img alt="Qt" src="https://img.shields.io/badge/UI-PySide6%206.12-22C3D6">
  <img alt="python-can" src="https://img.shields.io/badge/python--can-4.6-152232">
  <img alt="Plataforma" src="https://img.shields.io/badge/Windows-11%20x64-1E2C3C">
  <img alt="Versão" src="https://img.shields.io/badge/vers%C3%A3o-1.0.0-F59E0B">
  <a href="LICENSE"><img alt="Licença" src="https://img.shields.io/badge/licen%C3%A7a-GPL--3.0--or--later-10B981"></a>
</p>

<p align="center">
  <img src="docs/screenshots/03_monitor_fixed.png" alt="CAN Monitor com decodificação DBC em tempo real" width="900">
</p>

---

## Sumário

- [Download](#download)
- [Visão geral](#visão-geral)
- [Capturas de tela](#capturas-de-tela)
- [Módulos da v1.0](#módulos-da-v10)
- [Hardware suportado](#hardware-suportado)
- [Arquitetura](#arquitetura)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Primeiros passos (desenvolvimento)](#primeiros-passos-desenvolvimento)
- [Uso rápido sem hardware (Virtual CAN)](#uso-rápido-sem-hardware-virtual-can)
- [Scripts de automação](#scripts-de-automação)
- [Testes e qualidade](#testes-e-qualidade)
- [Build: Portable e Instalador Windows](#build-portable-e-instalador-windows)
- [Dados do usuário e modo portátil](#dados-do-usuário-e-modo-portátil)
- [Segurança operacional](#segurança-operacional)
- [Licenciamento](#licenciamento)

---

## Download

Instalador e versão portátil para **Windows 10/11 x64** na página de
[Releases](https://github.com/andersonrizada/CanBUS_Studio/releases/latest), com checksums SHA-256.

**Code signing policy:** Free code signing provided by [SignPath.io](https://about.signpath.io),
certificate by [SignPath Foundation](https://signpath.org). Veja o que é assinado, a equipe e a
política de privacidade em [CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md).

## Visão geral

O **CANBUS Studio** é um analisador CAN profissional que pode ser usado tanto como ferramenta genérica
(indústria, robótica, automação, sistemas embarcados) quanto como bancada automotiva avançada
(DBC + ISO-TP + UDS). Todos os módulos são entregues juntos na versão 1.0, mas o **núcleo CAN
(`core/`) é rigorosamente desacoplado** das extensões automotivas (`protocols/`, `scripting/`) e dos
adaptadores de hardware (`hardware/`).

O documento de requisitos completo está em [README.prd](README.prd).

## Capturas de tela

Todas as telas abaixo foram capturadas com o **Virtual CAN** e a ECU simulada, sem nenhum hardware.
Para gerá-las de novo: `.\.venv\Scripts\python scripts\capture_screenshots.py`.

### Visão geral e conexão

| Dashboard | Connection Manager |
|---|---|
| ![Dashboard com conexão, contadores, módulos ativos e IDs mais frequentes](docs/screenshots/01_dashboard.png) | ![Connection Manager com interface, bitrates, simulação e matriz de capacidades](docs/screenshots/02_connection_disconnected.png) |
| Estado da conexão, taxa, bus load, saúde das filas e atalhos. | Interface, canal, Classical/FD, bit timing e capacidades do adaptador. |

### Monitoramento

| CAN Monitor — Fixed | CAN Monitor — Trace |
|---|---|
| ![Monitor Fixed com sinais DBC decodificados e bytes alterados destacados](docs/screenshots/03_monitor_fixed.png) | ![Monitor Trace cronológico](docs/screenshots/04_monitor_trace.png) |
| Um ID por linha, sinais DBC como filhos e destaque dos bytes que mudaram. | Fluxo cronológico com busca, pausa e cópia. |

| Estatísticas | Tema claro |
|---|---|
| ![Estatísticas com gráficos de taxa e carga e tabela por ID](docs/screenshots/08_statistics.png) | ![Monitor no tema claro](docs/screenshots/17_monitor_light_theme.png) |
| Taxa, carga estimada, ciclo por ID e saúde das filas internas. | Temas escuro e claro, trocados ao vivo. |

### Transmissão e filtros

| Transmit | Filtros |
|---|---|
| ![Transmit com frame raw e transmissões cíclicas CAN e CAN FD](docs/screenshots/05_transmit.png) | ![Filtros de software e hardware com alterações pendentes](docs/screenshots/06_filters.png) |
| Frames raw/DBC, cíclicos Classical e FD/BRS e STOP ALL. | Regras por ID, intervalo, máscara, direção e DBC, com escopo por módulo. |

### Gravação, replay e gráficos

| Logger | Replay |
|---|---|
| ![Logger gravando em ASC com contadores e histórico de sessões](docs/screenshots/07_logger_recording.png) | ![Replay de captura ASC com prévia e seleção de IDs](docs/screenshots/10_replay.png) |
| ASC/BLF/CSV/SQLite/MF4, sem descarte silencioso, com histórico de sessões. | Pipeline local ou barramento, velocidade, intervalo e IDs. |

| Plotter |  |
|---|---|
| ![Plotter com quatro sinais em eixos sincronizados e cursores A/B](docs/screenshots/09_plotter.png) | Até 4 eixos sincronizados, cursores A/B com Δ, pausa e exportação PNG/CSV/MF4. |

### Automotivo: DBC, ISO-TP e UDS

| DBC Manager | ISO-TP Console |
|---|---|
| ![DBC Manager com árvore de mensagens e tabela de sinais](docs/screenshots/11_dbc_manager.png) | ![ISO-TP Console com PDUs multi-frame](docs/screenshots/12_isotp.png) |
| Vários bancos com prioridade, sinais, mapa de bits e conflitos. | PDUs segmentadas com Flow Control, padding e CAN FD. |

| UDS — DIDs | UDS — DTCs |
|---|---|
| ![UDS Diagnostics lendo o catálogo de DIDs](docs/screenshots/13_uds_dids.png) | ![UDS Diagnostics listando DTCs com flags de status](docs/screenshots/14_uds_dtcs.png) |
| Sessões, Security Access, leitura/escrita de DIDs e log de PDUs. | DTCs com máscara de status, snapshot, dados estendidos e limpeza confirmada. |

### Automação e sobre

| Scripting | Sobre e licenças |
|---|---|
| ![Editor de scripts Python executando varredura de DIDs UDS](docs/screenshots/15_scripting.png) | ![Tela Sobre com autor, licença GPL e componentes de terceiros](docs/screenshots/16_settings_about.png) |
| Editor Python com a API `canbus`, console e execução interrompível. | Autor, licença, link do código-fonte e componentes de terceiros. |

## Módulos da v1.0

| Módulo | O que faz |
|---|---|
| **Dashboard** | Estado da conexão, métricas ao vivo (RX/TX, msg/s, bus load, erros, saúde da fila), módulos ativos e atalhos rápidos. |
| **Connection Manager** | Descoberta de backends e canais, Classical CAN / CAN FD, bitrates nominal e de dados, bit timing, Listen-Only, **matriz de capacidades** do hardware, verificação de DLLs de fabricante e perfis salvos. |
| **CAN Monitor** | Modos **Trace** (cronológico, buffer circular) e **Fixed/Overwrite** (por ID, com `Δt`, Hz e *byte-diff highlight*), decodificação **DBC inline**, painel de detalhes (bits/hex/ASCII/sinais), pausa visual sem parar a captura, busca, ordenação e cópia em texto/CSV/hex. |
| **CAN Transmit** | Envio **Raw** com validação estrita (ID, DLC, comprimentos FD, BRS), envio por **sinais DBC**, agendador **cíclico** com *STOP ALL TX* e cancelamento automático na desconexão, presets e histórico. |
| **Filters** | Filtros por ID/lista, intervalo, máscara, formato, direção, tipo, protocolo, conteúdo de payload e mensagem/ECU DBC — com distinção explícita entre **Hardware/Driver** e **Software**. |
| **CAN Logger** | Gravação em **ASC, BLF, CSV, SQLite e MF4** em worker dedicado, divisão automática de arquivos, metadados no SQLite e marcação `PARTIAL_DROPPED` quando há perdas internas. |
| **Statistics** | Contadores globais, msg/s atual e pico, **bus load estimado** (inclusive FD+BRS), estatísticas por ID (`Δt` min/méd/máx, Hz, participação). |
| **Signal Plotter** | Gráficos em tempo real (PyQtGraph + NumPy) de sinais DBC ou bytes raw, múltiplos eixos, cursores `Δt`/`Δy`, janela deslizante e exportação PNG/CSV. |
| **CAN Replay** | Reprodução de ASC/BLF/CSV/SQLite/MF4 com velocidade (0.25x–Máxima), intervalo, loop, filtro de IDs, destino virtual/local e **trava de segurança** para hardware físico. |
| **DBC Manager** | Múltiplos `.dbc`/`.sym`/`.kcd`/`.arxml`, árvore ECUs → Mensagens → Sinais, **mapa de bits** (8×8 ou FD), relatório de erros de importação e auto-carregamento. |
| **ISO-TP Console** | ISO 15765-2 com todos os modos de endereçamento, BS, STmin, padding, timeouts e CAN FD; histórico de PDUs. |
| **UDS Diagnostics** | ISO 14229-1: `0x10`, `0x11`, `0x22`, `0x2E`, `0x27` (Seed→Key plugável), `0x19` (DTCs P/C/B/U + status bits), `0x14`, `0x31`, `0x3E` (TesterPresent periódico) e **Raw Request** com tradução de NRCs. |
| **Scripting** | Editor Python com realce de sintaxe, API controlada `canbus` (bus, DBC, ISO-TP, UDS), execução em worker cancelável e scripts de exemplo. |
| **Settings** | Tema Dark/Light, desempenho (buffers, taxa de atualização, filas), caminhos de dados e licenças. |

## Hardware suportado

| Fabricante / Tecnologia | Backend `python-can` | Requisito externo no Windows |
|---|---|---|
| Virtual CAN (+ simulador de tráfego e ECU UDS) | `virtual` / `udp_multicast` | Nenhum |
| PEAK PCAN | `pcan` | Driver PEAK + `PCANBasic.dll` |
| Kvaser | `kvaser` | Kvaser Drivers (`canlib32.dll`) |
| Vector | `vector` | Vector XL Driver Library (`vxlapi64.dll`) |
| IXXAT | `ixxat` | HMS/IXXAT VCI v4 (`vcinpl2.dll`) |
| CANable / candleLight | `candle` / `gs_usb` | WinUSB (nativo ou via Zadig) |
| CANalyst-II | `canalystii` | WinUSB / libusb |
| SLCAN (LAWICEL / USB-Serial) | `slcan` | Driver USB-Serial (porta COM) |

DLLs proprietárias **não são redistribuídas**; o CANBUS Studio detecta sua ausência e orienta a
instalação do driver oficial. A `libusb-1.0.dll` (Apache-2.0) é embutida.

## Arquitetura

Arquitetura em camadas com pipeline orientado a eventos:

```text
 Presentation (ui/)        PySide6 + PyQtGraph — sem lógica CAN, atualização em lotes (20–30 Hz)
        │  Qt Signals / DTOs
 Application (services/)   Connection · Monitor · Transmission · Filter · Logging · Statistics
        │                  Replay · DBC · ISO-TP · UDS · Scripting
 Protocols (protocols/)    cantools (DBC) · can-isotp (ISO 15765-2) · udsoncan (ISO 14229-1)
        │
 Core (core/)              CANMessage · CANConfiguration · CANCapabilities · CANFilter
        │                  BusDispatcher (filas bounded + contagem de perdas) · EventBus
 Hardware (hardware/)      Adaptadores multi-fabricante + matriz de capacidades + driver checker
 Infrastructure            SQLite + migrações · ASC/BLF/CSV/SQLite/MF4 · paths · app.log
```

Pipeline de concorrência: o `Notifier` do python-can entrega frames ao `BusDispatcher`, que os
normaliza em `CANMessage` e distribui para **filas independentes e limitadas** (Monitor, Logger,
Estatísticas, Plotter, ISO-TP, Scripts). Cada fila tem seu próprio contador de descartes — uma UI
lenta nunca atrasa o Logger nem o temporizador ISO-TP.

Regras da camada `core/`: zero dependência de Qt e de bibliotecas automotivas.

## Estrutura do repositório

```text
CanBUS_Studio/
├── Logos/                        Identidade visual oficial
├── src/canbus_studio/
│   ├── app/                      Container da aplicação, bootstrap e preferências (Pydantic)
│   ├── core/                     Núcleo CAN agnóstico
│   ├── hardware/                 Registro de backends, capacidades, drivers e adaptadores
│   ├── protocols/                dbc/ · isotp/ · uds/ (inclui simulador de ECU)
│   ├── scripting/                Motor de scripts, API `canbus` e templates
│   ├── services/                 Casos de uso independentes da UI
│   ├── infrastructure/           database/ · file_formats/ · logging/ · storage/
│   ├── ui/                       Janela principal, tema e uma pasta por tela
│   └── resources/                Ícones, estilos, imagens, DBC de exemplo
├── tests/                        unit · integration · ui · hardware · performance
├── docs/screenshots/             Capturas de tela usadas neste README
├── scripts/                      generate_icons.py · capture_screenshots.py · collect_licenses.py · build_*.ps1
└── packaging/                    pyinstaller/ · inno/ · licenses/
```

## Primeiros passos (desenvolvimento)

Pré-requisitos: **Windows 11 x64** e **Python 3.12 x64**. O ambiente `.venv` do projeto já contém
todas as dependências congeladas em [requirements.txt](requirements.txt).

```powershell
# Criar o ambiente (apenas se ainda não existir)
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt

# Instalar o pacote em modo editável
.\.venv\Scripts\python -m pip install -e . --no-deps

# Executar
.\.venv\Scripts\python -m canbus_studio
```

## Uso rápido sem hardware (Virtual CAN)

1. Abra o **Dashboard** e clique em **Iniciar Virtual CAN** — o simulador injeta tráfego Classical e
   FD compatível com o DBC de exemplo (`resources/dbc/canbus_studio_demo.dbc`), que é carregado
   automaticamente.
2. Abra o **Monitor** e alterne entre *Trace* e *Fixed* — os sinais (RPM, temperatura, velocidade…)
   aparecem decodificados.
3. Em **UDS Diagnostics**, use o perfil *Simulador (0x7E0/0x7E8)*: o simulador de ECU responde a
   sessões, leitura de VIN (`0xF190`), Security Access (algoritmo de exemplo), DTCs e rotinas.
4. Em **Plotter**, adicione `EngineData.EngineSpeed` e `VehicleDynamics.VehicleSpeed`.

## Scripts de automação

Os scripts recebem o objeto `canbus` já injetado:

```python
# Aguarda o RPM e responde com um frame de teste
msg = canbus.wait_for(0x100, timeout=2.0)
canbus.log(f"RPM = {canbus.decode(msg)['EngineSpeed']}")
canbus.send(0x321, "01 02 03 04", fd=False)

# Diagnóstico
canbus.uds.change_session(0x03)
vin = canbus.uds.read_did(0xF190)
canbus.log(f"VIN: {vin}")
```

Exemplos prontos em `src/canbus_studio/scripting/templates/`.

## Testes e qualidade

```powershell
.\.venv\Scripts\python -m pytest                      # unit + integration + ui
.\.venv\Scripts\python -m pytest -m performance       # benchmarks de vazão/fila/CPU
.\.venv\Scripts\python -m pytest -m hardware          # bancada física (opcional)
.\.venv\Scripts\python -m ruff check src tests
```

Por padrão, as suítes `performance` e `hardware` ficam fora da execução padrão.

## Build: Portable e Instalador Windows

```powershell
.\.venv\Scripts\python scripts\generate_icons.py      # Logos/ -> app.ico + assets
.\scripts\build_portable.ps1                          # dist\CANBUS-Studio-1.0.0-Portable-x64.zip
.\scripts\build_installer.ps1                         # dist\CANBUS-Studio-Setup-1.0.0-x64.exe
```

- PyInstaller em modo **`onedir`** (exigência LGPLv3: bibliotecas substituíveis em `_internal/`).
- Módulos Qt não utilizados (`QtWebEngine*`, `Qt3D*`, `QtMultimedia*`, `QtQuick*`) são excluídos.
- `build_portable.ps1` gera `packaging/licenses/THIRD_PARTY_LICENSES.txt` (`scripts/collect_licenses.py`),
  congela o app, monta `dist\CANBUS-Studio-Portable\` e valida o executável com `--smoke-test` e
  `--self-test` antes de compactar. Parâmetros: `-SkipSmokeTest`, `-NoZip`, `-Clean`.
- O instalador requer **Inno Setup 6** (`ISCC.exe`) no PATH ou no local padrão
  (`winget install --id JRSoftware.InnoSetup -e`). Use `-Rebuild` para refazer o bundle portátil.
- Drivers de fabricantes (PEAK, Kvaser, Vector, IXXAT) **não** são redistribuídos; instale-os à parte.

### Release automatizada (GitHub Actions + SignPath)

O workflow [.github/workflows/release.yml](.github/workflows/release.yml) roda em agentes Windows
do GitHub a cada tag `vX.Y.Z` (ou manualmente). Ele faz lint, testes, bundle portátil com smoke
test e autoteste, assina `CANBUS-Studio.exe`, gera e assina o instalador, monta o ZIP e o
`SHA256SUMS.txt` e anexa tudo à release. A assinatura usa a SignPath Foundation (configurações em
[.signpath/](.signpath/)) e só é feita quando as variáveis `SIGNPATH_*` estão configuradas; cada
release exige aprovação manual no portal da SignPath.

```powershell
git tag -a v1.0.1 -m "CANBUS Studio 1.0.1"; git push origin v1.0.1
```

### Linha de comando

```powershell
CANBUS-Studio.exe [arquivos...]     # .dbc -> DBC Manager; .blf/.asc/.csv/.mf4/.sqlite -> Replay
  --virtual                         # conecta ao Virtual CAN com simulador ao iniciar
  --last-profile                    # reconecta ao último perfil de conexão
  --data-dir PASTA                  # diretório de dados alternativo
  --self-test                       # autodiagnóstico (DBC, formatos, UDS, libusb, backends, GUI)
  --smoke-test MS                   # abre a janela, percorre as telas e sai após MS ms
  --version
```

## Dados do usuário e modo portátil

| Modo | Detecção | Diretório de dados |
|---|---|---|
| Instalado | padrão | `%LOCALAPPDATA%\CANBUS-Studio` |
| Portátil | arquivo `portable.flag` ao lado do executável | `.\data` (com fallback para `%LOCALAPPDATA%` se somente leitura) |
| Desenvolvimento | execução a partir do código-fonte | `%LOCALAPPDATA%\CANBUS-Studio` (ou `CANBUS_STUDIO_DATA_DIR`) |

O diretório contém `canbus_studio.db` (SQLite), `logs/app.log`, `captures/` e `scripts/`.

## Segurança operacional

- A aplicação **inicia em modo somente monitoramento**; transmitir exige conexão fora de Listen-Only
  e ação explícita.
- Transmissões cíclicas, Replay, TesterPresent e scripts são **cancelados automaticamente** na
  desconexão ou em erro crítico de barramento.
- Confirmação explícita obrigatória para: **Replay em hardware físico**, **ECU Reset (`0x11`)**,
  **Clear DTC (`0x14`)**, **Write DID (`0x2E`)** e **Routine Control (`0x31`)** — todas auditadas no log.
- RX e TX têm cores inequívocas (ciano/verde × âmbar).

## Licenciamento

**CANBUS Studio** — Copyright (C) 2026 **Anderson Dantas Duarte** &lt;andersonrizada@gmail.com&gt;

Este programa é software livre: você pode redistribuí-lo e/ou modificá-lo sob os termos da
**GNU General Public License**, publicada pela Free Software Foundation, na versão 3 da Licença ou
(a seu critério) em qualquer versão posterior (**GPL-3.0-or-later**). Ele é distribuído na esperança
de que seja útil, mas **sem nenhuma garantia**. Texto completo em [LICENSE](LICENSE).

- Dependências, versões, licenças, links e obrigações de distribuição:
  [THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md) (gerado por `scripts/collect_licenses.py`).
- Textos completos que acompanham os binários:
  [packaging/licenses/THIRD_PARTY_LICENSES.txt](packaging/licenses/THIRD_PARTY_LICENSES.txt), também
  disponíveis no menu *Ajuda → Sobre / Licenças*.
- Os componentes LGPL (Qt/PySide6, python-can, asammdf, candle, libusb) são distribuídos em modo
  `onedir`, com as bibliotecas como arquivos separados e substituíveis.
