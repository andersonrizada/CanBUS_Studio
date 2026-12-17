# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Anderson Dantas Duarte
"""Decodificação ISO 14229 / SAE J2012: DTCs (P/C/B/U), bits de status e NRCs."""

from __future__ import annotations

from dataclasses import dataclass, field

_LETTERS = "PCBU"

STATUS_BITS: list[tuple[int, str, str]] = [
    (0, "testFailed", "Falha no teste mais recente"),
    (1, "testFailedThisOperationCycle", "Falhou neste ciclo de operação"),
    (2, "pendingDTC", "DTC pendente"),
    (3, "confirmedDTC", "DTC confirmado"),
    (4, "testNotCompletedSinceLastClear", "Teste não concluído desde a última limpeza"),
    (5, "testFailedSinceLastClear", "Falhou desde a última limpeza"),
    (6, "testNotCompletedThisOperationCycle", "Teste não concluído neste ciclo"),
    (7, "warningIndicatorRequested", "Indicador de aviso (MIL) solicitado"),
]

NRC_NAMES: dict[int, tuple[str, str]] = {
    0x10: ("generalReject", "Rejeição geral"),
    0x11: ("serviceNotSupported", "Serviço não suportado"),
    0x12: ("subFunctionNotSupported", "Subfunção não suportada"),
    0x13: ("incorrectMessageLengthOrInvalidFormat", "Comprimento ou formato da mensagem inválido"),
    0x14: ("responseTooLong", "Resposta longa demais"),
    0x21: ("busyRepeatRequest", "ECU ocupada — repita a requisição"),
    0x22: ("conditionsNotCorrect", "Condições incorretas para executar o serviço"),
    0x24: ("requestSequenceError", "Erro de sequência da requisição"),
    0x25: ("noResponseFromSubnetComponent", "Sem resposta de componente da sub-rede"),
    0x26: ("failurePreventsExecutionOfRequestedAction", "Falha impede a execução"),
    0x31: ("requestOutOfRange", "Parâmetro fora da faixa / DID inexistente"),
    0x33: ("securityAccessDenied", "Acesso de segurança negado (desbloqueie via 0x27)"),
    0x34: ("authenticationRequired", "Autenticação necessária"),
    0x35: ("invalidKey", "Chave inválida"),
    0x36: ("exceededNumberOfAttempts", "Número de tentativas excedido"),
    0x37: ("requiredTimeDelayNotExpired", "Tempo de espera obrigatório não expirou"),
    0x70: ("uploadDownloadNotAccepted", "Upload/Download não aceito"),
    0x71: ("transferDataSuspended", "Transferência suspensa"),
    0x72: ("generalProgrammingFailure", "Falha geral de programação"),
    0x73: ("wrongBlockSequenceCounter", "Contador de bloco incorreto"),
    0x78: ("requestCorrectlyReceived-ResponsePending", "Requisição recebida — resposta pendente"),
    0x7E: ("subFunctionNotSupportedInActiveSession", "Subfunção não suportada na sessão ativa"),
    0x7F: ("serviceNotSupportedInActiveSession", "Serviço não suportado na sessão ativa"),
    0x81: ("rpmTooHigh", "Rotação alta demais"),
    0x82: ("rpmTooLow", "Rotação baixa demais"),
    0x83: ("engineIsRunning", "Motor em funcionamento"),
    0x84: ("engineIsNotRunning", "Motor desligado"),
    0x85: ("engineRunTimeTooLow", "Tempo de funcionamento do motor insuficiente"),
    0x86: ("temperatureTooHigh", "Temperatura alta demais"),
    0x87: ("temperatureTooLow", "Temperatura baixa demais"),
    0x88: ("vehicleSpeedTooHigh", "Velocidade alta demais"),
    0x89: ("vehicleSpeedTooLow", "Velocidade baixa demais"),
    0x8A: ("throttle/PedalTooHigh", "Pedal acionado demais"),
    0x8B: ("throttle/PedalTooLow", "Pedal acionado de menos"),
    0x8C: ("transmissionRangeNotInNeutral", "Transmissão fora de neutro"),
    0x8D: ("transmissionRangeNotInGear", "Transmissão fora de marcha"),
    0x8F: ("brakeSwitch(es)NotClosed", "Pedal de freio não pressionado"),
    0x90: ("shifterLeverNotInPark", "Alavanca fora de P"),
    0x91: ("torqueConverterClutchLocked", "Embreagem do conversor travada"),
    0x92: ("voltageTooHigh", "Tensão alta demais"),
    0x93: ("voltageTooLow", "Tensão baixa demais"),
}

SERVICE_NAMES: dict[int, str] = {
    0x10: "DiagnosticSessionControl",
    0x11: "ECUReset",
    0x14: "ClearDiagnosticInformation",
    0x19: "ReadDTCInformation",
    0x22: "ReadDataByIdentifier",
    0x23: "ReadMemoryByAddress",
    0x27: "SecurityAccess",
    0x28: "CommunicationControl",
    0x2E: "WriteDataByIdentifier",
    0x2F: "InputOutputControlByIdentifier",
    0x31: "RoutineControl",
    0x34: "RequestDownload",
    0x36: "TransferData",
    0x37: "RequestTransferExit",
    0x3E: "TesterPresent",
    0x85: "ControlDTCSetting",
}

SESSION_NAMES = {0x01: "Default", 0x02: "Programming", 0x03: "Extended", 0x04: "Safety System"}
RESET_NAMES = {0x01: "Hard Reset", 0x02: "Key Off/On", 0x03: "Soft Reset"}


def nrc_text(code: int) -> str:
    name, desc = NRC_NAMES.get(code, ("unknown", "NRC desconhecido / específico do fabricante"))
    return f"0x{code:02X} {name} — {desc}"


def format_dtc(dtc: int, with_ftb: bool = True) -> str:
    """Converte DTC de 3 bytes em notação SAE (ex.: ``0x030100`` → ``P0301-00``)."""
    high = (dtc >> 8) & 0xFFFF
    letter = _LETTERS[(high >> 14) & 0x3]
    code = f"{letter}{(high >> 12) & 0x3}{(high >> 8) & 0xF:X}{(high >> 4) & 0xF:X}{high & 0xF:X}"
    return f"{code}-{dtc & 0xFF:02X}" if with_ftb else code


def parse_dtc(text: str) -> int:
    """Inverso de :func:`format_dtc` (aceita ``P0301``, ``P0301-1A`` ou hex ``030100``)."""
    t = text.strip().upper().replace(" ", "")
    if t and t[0] in _LETTERS:
        base, _, ftb = t.partition("-")
        if len(base) != 5:
            raise ValueError(f"DTC inválido: {text}")
        high = (_LETTERS.index(base[0]) << 14) | (int(base[1], 16) << 12) | int(base[2:], 16)
        return (high << 8) | (int(ftb, 16) if ftb else 0)
    return int(t.removeprefix("0X"), 16)


def status_flags(status: int) -> list[str]:
    return [name for bit, name, _d in STATUS_BITS if status >> bit & 1]


@dataclass
class DtcRecord:
    code: int
    status: int
    snapshots: list[dict] = field(default_factory=list)
    extended: list[dict] = field(default_factory=list)

    @property
    def sae(self) -> str:
        return format_dtc(self.code)

    @property
    def flags(self) -> list[str]:
        return status_flags(self.status)

    @property
    def category(self) -> str:
        return {"P": "Powertrain", "C": "Chassis", "B": "Body", "U": "Network"}[self.sae[0]]
