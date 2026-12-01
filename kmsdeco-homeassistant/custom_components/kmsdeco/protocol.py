"""KMSdeco (com.ruixin.led2020) payload encoder.

The lights use a cheap 2.4 GHz receiver. The app emulates its frames with a
non-connectable BLE advertisement whose manufacturer data (company id 0x0F71)
is pre-whitened for BLE channel 37, so the radio's own whitening cancels out.
Verified byte-for-byte against the app's code and an Android HCI snoop log.
"""
from __future__ import annotations

COMPANY_ID = 0x0F71
_ADDRESS = bytes((0x71, 0x0F, 0x55, 0x63, 0x5B, 0x16, 0x2C))
_REMOTE_ID = bytes((0x83, 0x67, 0x19))  # hard-coded in the app

KEY_ON = 1
KEY_OFF = 2
KEY_MODE_FIRST = 3  # 3..12 = mode 1..10
KEY_DIMMER_FIRST = 13  # 13..16 = dimmer step 0..3
KEY_SPEED_FIRST = 17  # 17..20 = speed step 0..3
KEY_TIMER_4H = 21
KEY_TIMER_6H = 22
KEY_TIMER_8H = 23
KEY_TIMER_CYCLE = 24  # 6 h on / 6 h off (or 3 h on / 9 h off)
KEY_TIMER_OFF = 25

MODES = [
    "Combination",
    "In waves",
    "Sequential",
    "Slow glow",
    "Chasing/flash",
    "Slow fade",
    "Twinkle/flash",
    "Steady on (A)",
    "Steady on (B)",
    "Steady on",
]


def _rev8(value: int) -> int:
    return int(f"{value & 0xFF:08b}"[::-1], 2)


def _whiten(buf: bytearray, seed: int) -> None:
    reg = [1] + [(seed >> (6 - i)) & 1 for i in range(1, 7)]
    for i, byte in enumerate(buf):
        out = 0
        for bit in range(8):
            feedback = reg[3] ^ reg[6]
            reg[3], reg[2], reg[1], reg[0] = reg[2], reg[1], reg[0], reg[6]
            reg[6], reg[5], reg[4] = reg[5], reg[4], feedback
            out |= (((byte >> bit) & 1) ^ reg[0]) << bit
        buf[i] = out


def build_payload(page: int, groups: int, key: int, check: int, extra: int = 0) -> bytes:
    """Port of BlueSend.send(): returns the 21 manufacturer-data bytes after the company id."""
    buf = bytearray(33)
    for i, j in enumerate((0, 1, 2, 6, 5, 4, 3)):
        buf[12 + i] = _rev8(_ADDRESS[j])
    buf[19] = 0xCF
    buf[20] = 0x0C
    buf[21:24] = _REMOTE_ID
    buf[26] = page & 0xFF
    buf[27] = groups & 0xFF
    buf[28] = key & 0xFF
    buf[29] = check & 0xFF
    buf[30] = extra & 0xFF
    buf[31] = 1
    buf[32] = sum(buf[21:32]) & 0xFF
    _whiten(buf, 37)  # bytes 0..11 stand in for PDU header + AdvA + AD header
    return bytes(buf[12:33])


def control_payload(key: int, groups: int) -> bytes:
    """A key press on the app's control page, sent to a group bitmask (bit0 = group 1)."""
    return build_payload(0, groups, key, groups + key)


def pair_payload(group: int) -> bytes:
    """'Device Setting' page in the app: assign lights to group 1..8."""
    bit = 1 << (group - 1)
    return build_payload(1, bit, 0, 1 + bit)


def adv_data(payload: bytes) -> bytes:
    """Complete legacy advertising data: one manufacturer AD structure and nothing else.

    No Flags AD may precede it, otherwise the whitening no longer lines up.
    """
    body = bytes((0xFF, COMPANY_ID & 0xFF, COMPANY_ID >> 8)) + payload
    return bytes((len(body),)) + body
