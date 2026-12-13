"""Native LW-6.01P status and configuration commands."""

import re

import lwtek_core as core


def packed_com_command(payload, prefer_packed=False):
    suffix = payload.removeprefix(core.PREFIX)
    if (prefer_packed or len(payload) > 30) and payload.startswith(core.PREFIX):
        match = re.fullmatch(r"(?:[0-9A-F]{2}){1,30}", suffix)
        if match:
            return b"\xBA\x05" + bytes.fromhex(suffix)
    return core.com_command(payload)


def hid_exchange(device, opcode, body=b""):
    request = bytes((0xBA, opcode, len(body))) + body
    if device.write(request.ljust(core.REPORT_SIZE, b"\0")) != core.REPORT_SIZE:
        raise OSError("Short native HID write.")
    response = bytes(device.read(core.REPORT_SIZE, 1200))
    if len(response) != core.REPORT_SIZE or response[:2] != request[:2]:
        raise OSError(f"Expected a 64-byte BA {opcode:02X} HID response.")
    if response[2]:
        raise OSError(f"HID status 0x{response[2]:02X} for BA {opcode:02X}.")
    count = response[3]
    if count > 60:
        raise OSError("Invalid HID response length byte.")
    return response[4:4 + count]


def com_exchange(device, opcode, body, count):
    request = bytes((0xBA, opcode)) + body
    if device.write(request) != len(request):
        raise OSError("Short native USB-COM write.")
    response = device.read(2 + count)
    if len(response) != 2 + count or response[:2] != request[:2]:
        raise OSError(f"Expected BA {opcode:02X} and {count} reply byte(s) over COM. "
                      f"Received {response.hex(' ').upper() or 'no bytes'}.")
    return response[2:]


# Display only the controller setting fields, inventory counters and signatures.
LIVE_BLOCKS = tuple((offset, 16) for offset in range(0, 0x80, 16)) + (
    (0x80, 16), (0x90, 9), (0xE8, 4), (0xF0, 4),
)


def read_live(device, over_hid, cancelled, progress):
    record = bytearray(core.RECORD_SIZE)
    for index, (offset, size) in enumerate(LIVE_BLOCKS, 1):
        if cancelled():
            raise InterruptedError("Read cancelled.")
        if over_hid:
            reply = hid_exchange(device, 0x4D, offset.to_bytes(4, "big") + bytes((size,)))
        else:
            reply = com_exchange(device, 0x09, offset.to_bytes(2, "big") + bytes((size,)), size)
        if len(reply) != size:
            raise OSError(f"Incorrect data length for live settings at +0x{offset:02X}.")
        record[offset:offset + size] = reply
        progress(index, len(LIVE_BLOCKS))
    if not core.valid_record(record):
        raise ValueError("The running settings have unexpected record signatures.")
    return [(key, value) for key, value in core.config_fields(record) if key != "Pairing records present"]


def hid_status(device):
    reply = hid_exchange(device, 0x53)
    if len(reply) != 5:
        raise OSError(f"Expected five HID status bytes, received {len(reply)}.")
    flags, transport, battery, state, marker = reply
    return [
        ("Raw status", reply.hex(" ").upper()),
        ("USB session flag (bit 0)", str(bool(flags & 0x01))),
        ("Radio link state (bit 1)", str(bool(flags & 0x02))),
        ("Identity validation result (bit 5)", "Fallback result" if flags & 0x20 else "Clear"),
        ("Unresolved status bit 6", str(bool(flags & 0x40))),
        ("Runtime transport value", str(transport)),
        ("Battery level value", str(battery)),
        ("Unresolved runtime byte", f"0x{state:02X}"),
        ("Report marker", f"0x{marker:02X}"),
    ]


def radio_identifier(device):
    reply = hid_exchange(device, 0x50)
    if len(reply) != 6:
        raise OSError(f"Expected a six-byte radio identifier, received {len(reply)}.")
    return [("Radio identifier", reply.hex().upper())]


def com_status(device, action):
    selector, size, label = {
        "Firmware version": (1, len("SW:LW-6.01P"), "Firmware version"),
        "Battery level": (2, 1, "Battery level value"),
        "Inventory count (low 16 bits)": (3, 2, "Inventory count (low 16 bits)"),
    }[action]
    data = com_exchange(device, 0x0A, selector.to_bytes(2, "big"), size)
    value = data.decode("ascii", "replace") if selector == 1 else str(int.from_bytes(data, "big"))
    return [(label, value)]


def uart_payload(text):
    data = core.hex_bytes(text, 30)
    if not data:
        raise ValueError("Enter 1–30 UART bytes as hexadecimal pairs.")
    return b"\xBA\x06" + data
