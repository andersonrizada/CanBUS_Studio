"""Modelo canônico de mensagem CAN (Classical CAN 2.0A/B e CAN FD).

Este módulo não depende de Qt nem de bibliotecas automotivas. A conversão de/para
``python-can`` é feita por importação tardia para manter o núcleo leve.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from canbus_studio.core.exceptions import ValidationError

if TYPE_CHECKING:  # pragma: no cover
    import can

STD_ID_MAX = 0x7FF
EXT_ID_MAX = 0x1FFFFFFF
CLASSIC_MAX_LEN = 8
FD_MAX_LEN = 64
FD_VALID_LENGTHS: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)

_DLC_TO_LEN = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)


class Direction(StrEnum):
    RX = "RX"
    TX = "TX"


class FrameType(StrEnum):
    DATA = "DATA"
    REMOTE = "RTR"
    ERROR = "ERR"


def dlc_to_length(dlc: int) -> int:
    """Converte o código DLC (0..15) em comprimento de payload FD."""
    if not 0 <= dlc <= 15:
        raise ValidationError(f"DLC inválido: {dlc}", hint="O DLC deve estar entre 0 e 15.")
    return _DLC_TO_LEN[dlc]


def length_to_dlc(length: int) -> int:
    """Converte o comprimento do payload no menor DLC capaz de contê-lo."""
    for dlc, size in enumerate(_DLC_TO_LEN):
        if length <= size:
            return dlc
    raise ValidationError(f"Comprimento {length} excede 64 bytes")


def fd_padded_length(length: int) -> int:
    """Menor comprimento FD válido que comporta ``length`` bytes."""
    return dlc_to_length(length_to_dlc(length))


_HEX_CLEAN = re.compile(r"[\s,:;\-_]|0x", re.IGNORECASE)


def parse_hex_payload(text: str) -> bytes:
    """Interpreta texto hexadecimal livre (``"01 02 0A"``, ``"01020A"``, ``"0x01,0x02"``)."""
    cleaned = _HEX_CLEAN.sub("", text.strip())
    if not cleaned:
        return b""
    if len(cleaned) % 2:
        raise ValidationError(
            "Payload hexadecimal com número ímpar de dígitos",
            hint="Cada byte deve ter dois dígitos hexadecimais (ex.: 0A).",
        )
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValidationError(
            "Payload contém caracteres não hexadecimais",
            hint="Use apenas 0-9 e A-F, separados ou não por espaços.",
        ) from exc


def parse_can_id(text: str | int) -> int:
    """Interpreta um CAN ID em hexadecimal (padrão) ou decimal com prefixo ``d``."""
    if isinstance(text, int):
        return text
    value = text.strip().lower()
    if not value:
        raise ValidationError("CAN ID vazio")
    try:
        if value.startswith("d"):
            return int(value[1:], 10)
        return int(value.removeprefix("0x"), 16)
    except ValueError as exc:
        raise ValidationError(f"CAN ID inválido: {text!r}", hint="Informe o ID em hexadecimal.") from exc


def format_hex(data: bytes | bytearray, sep: str = " ") -> str:
    return data.hex(sep).upper() if data else ""


def format_ascii(data: bytes | bytearray) -> str:
    return "".join(chr(b) if 32 <= b < 127 else "." for b in data)


def format_can_id(can_id: int, extended: bool, decimal: bool = False) -> str:
    if decimal:
        return str(can_id)
    return f"{can_id:08X}" if extended else f"{can_id:03X}"


@dataclass(slots=True)
class CANMessage:
    """Representação interna normalizada de um frame CAN.

    ``timestamp`` é sempre em segundos (epoch). ``data`` é imutável (``bytes``).
    """

    arbitration_id: int
    data: bytes = b""
    timestamp: float = 0.0
    is_extended_id: bool = False
    is_fd: bool = False
    bitrate_switch: bool = False
    error_state_indicator: bool = False
    is_remote_frame: bool = False
    is_error_frame: bool = False
    is_rx: bool = True
    dlc: int = -1
    channel: str = ""
    extra: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.data, bytes):
            self.data = bytes(self.data)
        if self.dlc < 0:
            self.dlc = len(self.data)

    # ------------------------------------------------------------------ propriedades
    @property
    def direction(self) -> Direction:
        return Direction.RX if self.is_rx else Direction.TX

    @property
    def frame_type(self) -> FrameType:
        if self.is_error_frame:
            return FrameType.ERROR
        if self.is_remote_frame:
            return FrameType.REMOTE
        return FrameType.DATA

    @property
    def format_label(self) -> str:
        return "EXT" if self.is_extended_id else "STD"

    @property
    def length(self) -> int:
        """Comprimento efetivo do payload (para RTR, o DLC solicitado)."""
        return self.dlc if self.is_remote_frame else len(self.data)

    @property
    def key(self) -> tuple[str, int, bool]:
        """Chave de agrupamento ``(bus, id, formato)`` usada no modo Fixed."""
        return (self.channel, self.arbitration_id, self.is_extended_id)

    @property
    def flags(self) -> list[str]:
        out: list[str] = []
        if self.is_fd:
            out.append("FD")
        if self.bitrate_switch:
            out.append("BRS")
        if self.error_state_indicator:
            out.append("ESI")
        return out

    def id_text(self, decimal: bool = False) -> str:
        return format_can_id(self.arbitration_id, self.is_extended_id, decimal)

    def hex_data(self) -> str:
        return format_hex(self.data)

    def copy_with(self, **changes: Any) -> CANMessage:
        return replace(self, **changes)

    # ------------------------------------------------------------------ validação
    def validate(self, fd_enabled: bool = True) -> None:
        """Valida estritamente o frame antes da transmissão.

        :param fd_enabled: indica se a conexão ativa está em modo CAN FD.
        :raises ValidationError: com mensagem e dica acionável em português.
        """
        validate_frame(
            can_id=self.arbitration_id,
            extended=self.is_extended_id,
            data=self.data,
            is_fd=self.is_fd,
            bitrate_switch=self.bitrate_switch,
            is_remote=self.is_remote_frame,
            fd_enabled=fd_enabled,
            dlc=self.dlc,
        )

    # ------------------------------------------------------------------ conversão
    @classmethod
    def from_python_can(cls, msg: can.Message, channel: str | None = None) -> CANMessage:
        ch = channel if channel is not None else (str(msg.channel) if msg.channel is not None else "")
        data = bytes(msg.data) if msg.data is not None else b""
        return cls(
            arbitration_id=msg.arbitration_id,
            data=data,
            timestamp=float(msg.timestamp or 0.0),
            is_extended_id=bool(msg.is_extended_id),
            is_fd=bool(msg.is_fd),
            bitrate_switch=bool(msg.bitrate_switch),
            error_state_indicator=bool(msg.error_state_indicator),
            is_remote_frame=bool(msg.is_remote_frame),
            is_error_frame=bool(msg.is_error_frame),
            is_rx=bool(getattr(msg, "is_rx", True)),
            dlc=int(msg.dlc) if msg.dlc is not None else len(data),
            channel=ch,
        )

    def to_python_can(self) -> can.Message:
        import can  # importação tardia: o core não exige python-can em tempo de import

        return can.Message(
            timestamp=self.timestamp,
            arbitration_id=self.arbitration_id,
            is_extended_id=self.is_extended_id,
            is_remote_frame=self.is_remote_frame,
            is_error_frame=self.is_error_frame,
            dlc=self.dlc if self.is_remote_frame else None,
            data=None if self.is_remote_frame else self.data,
            is_fd=self.is_fd,
            bitrate_switch=self.bitrate_switch,
            error_state_indicator=self.error_state_indicator,
            is_rx=self.is_rx,
            channel=self.channel or None,
            check=False,
        )


def validate_frame(
    *,
    can_id: int,
    extended: bool,
    data: bytes,
    is_fd: bool,
    bitrate_switch: bool = False,
    is_remote: bool = False,
    fd_enabled: bool = True,
    dlc: int | None = None,
) -> None:
    """Regras estritas de validação de frame (PRD §6.4)."""
    if extended:
        if not 0 <= can_id <= EXT_ID_MAX:
            raise ValidationError(
                f"Extended ID 0x{can_id:X} fora da faixa",
                hint="IDs estendidos (29-bit) vão de 0x00000000 a 0x1FFFFFFF.",
            )
    elif not 0 <= can_id <= STD_ID_MAX:
        raise ValidationError(
            f"Standard ID 0x{can_id:X} fora da faixa",
            hint="IDs padrão (11-bit) vão de 0x000 a 0x7FF. Marque 'Extended' para IDs maiores.",
        )

    length = len(data)
    if is_fd:
        if not fd_enabled:
            raise ValidationError(
                "Frame CAN FD em conexão Classical CAN",
                hint="Reconecte com o protocolo CAN FD habilitado para enviar frames FD.",
            )
        if is_remote:
            raise ValidationError("CAN FD não suporta Remote Frames (RTR)")
        if length not in FD_VALID_LENGTHS:
            raise ValidationError(
                f"Comprimento {length} inválido para CAN FD",
                hint="Comprimentos FD válidos: 0-8, 12, 16, 20, 24, 32, 48 ou 64 bytes "
                "(ou habilite o preenchimento automático).",
            )
    else:
        if bitrate_switch:
            raise ValidationError(
                "BRS só é permitido em frames CAN FD",
                hint="Marque 'FD' para usar Bit Rate Switch.",
            )
        if is_remote:
            req = dlc if dlc is not None and dlc >= 0 else 0
            if not 0 <= req <= CLASSIC_MAX_LEN:
                raise ValidationError(f"DLC {req} inválido para RTR", hint="Use DLC entre 0 e 8.")
            if length:
                raise ValidationError("Remote Frames (RTR) não carregam payload")
        elif length > CLASSIC_MAX_LEN:
            raise ValidationError(
                f"Payload de {length} bytes excede 8 bytes (Classical CAN)",
                hint="Reduza o payload ou use CAN FD (até 64 bytes).",
            )


def pad_fd_payload(data: bytes, pad_byte: int = 0x00) -> bytes:
    """Completa ``data`` até o próximo comprimento FD válido."""
    target = fd_padded_length(len(data))
    return data + bytes([pad_byte]) * (target - len(data))
