CANBUS Studio — Edição Portátil (Windows 10/11 x64)
====================================================

Como usar
---------
1. Extraia esta pasta para qualquer local (pendrive, área de trabalho, rede).
2. Execute CANBUS-Studio.exe. Não é necessário instalar Python nem ter privilégios de administrador.
3. Para testar sem hardware: Dashboard -> "Iniciar Virtual CAN" (tráfego de veículo simulado,
   DBC de demonstração e ECU UDS simulada em 0x7E0/0x7E8).

Dados do usuário
----------------
O arquivo "portable.flag" ativa o modo portátil: banco de dados, logs, capturas e scripts ficam
na subpasta "data" ao lado do executável. Se a pasta for somente leitura (ex.: mídia protegida),
os dados vão para %LOCALAPPDATA%\CANBUS-Studio automaticamente.

Conteúdo
--------
CANBUS-Studio.exe      Aplicação
_internal\             Runtime Python 3.12, Qt 6 (PySide6) e bibliotecas (substituíveis — LGPL)
resources\dbc\         DBC de demonstração compatível com o simulador Virtual CAN
resources\scripts\     Scripts de exemplo (também instalados em data\scripts\exemplos)
licenses\              Licença do CANBUS Studio e de todos os componentes de terceiros

Drivers de hardware
-------------------
Drivers de fabricantes (PEAK PCAN-Basic, Kvaser CANlib, Vector XL Driver Library, IXXAT VCI)
não são incluídos e devem ser instalados a partir do site de cada fabricante. A tela Connection
indica claramente quando um driver está ausente. Adaptadores candleLight/CANable (gs_usb) e
CANalyst-II usam a libusb-1.0.dll já embutida; no Windows podem exigir o driver WinUSB (Zadig).

Linha de comando
----------------
CANBUS-Studio.exe [arquivo.dbc | captura.blf/.asc/.csv/.mf4] [--virtual] [--last-profile]
                  [--data-dir PASTA]
