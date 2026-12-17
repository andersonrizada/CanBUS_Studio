"""Lê DTCs confirmados e exibe a tradução SAE + bits de status."""
canbus.uds.connect()
for dtc in canbus.uds.read_dtcs(0xFF):
    canbus.log(f"{dtc.sae:10s} status=0x{dtc.status:02X}  {', '.join(dtc.flags)}")
