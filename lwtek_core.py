"""LW-6.01P setup payloads, barcode rendering and saved-record decoding."""

from __future__ import annotations

import binascii
import hashlib
import html
import json
import re
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path


HERE = Path(__file__).resolve().parent
PREFIX = "%%SpecCode"
REPORT_SIZE = 64
CONFIG_START, CONFIG_END = 0x7D000, 0x80000
RECORD_SIZE = 244
KNOWN_IMAGES = {
    "fff4bd6729d6b3f68228b18368d8e30c561a5098f8034e3fa104247695bef02f": "LW-6.00B bootloader",
    "25afadb0ef5931f2fabc06d224b7bf37d62d79e04773ca58acc10d82bc1ec29a": "LW-6.01P application",
}
START_B, STOP = 104, 106
_patterns = (HERE / "code128_patterns.txt").read_text(encoding="ascii").split()
PATTERNS = dict(zip([*range(103), START_B, STOP], _patterns, strict=True))
CUSTOM_KEYS = {
    **{chr(ord("A") + i): 0x04 + i for i in range(26)},
    **{digit: 0x1E + i for i, digit in enumerate("1234567890")},
    "Enter": 0x28, "Escape": 0x29, "Backspace": 0x2A, "Tab": 0x2B, "Space": 0x2C,
    "Insert": 0x49, "Home": 0x4A, "Page Up": 0x4B, "Delete": 0x4C,
    "End": 0x4D, "Page Down": 0x4E, "Right Arrow": 0x4F, "Left Arrow": 0x50,
    "Down Arrow": 0x51, "Up Arrow": 0x52,
    **{f"F{i}": 0x39 + i for i in range(1, 13)},
    **{f"F{i}": 0x68 + i - 13 for i in range(13, 25)},
    **{f"Keypad {i}": 0x58 + i for i in range(1, 10)},
    "Keypad 0": 0x62, "Keypad Enter": 0x58,
}
CUSTOM_MODIFIERS = {"Ctrl": 0x01, "Shift": 0x02, "Alt": 0x04}


@dataclass(frozen=True)
class Step:
    name: str
    payload: str

    def __post_init__(self):
        if not isinstance(self.name, str) or not 1 <= len(self.name) <= 150 or not self.name.isprintable():
            raise ValueError("A step needs a printable name of 1–150 characters.")
        if not isinstance(self.payload, str) or not re.fullmatch(r"[ -~]{1,100}", self.payload):
            raise ValueError("A barcode needs 1–100 printable ASCII characters.")


def spec(name, opcode):
    return Step(name, PREFIX + opcode)


def custom_key_steps(slot, key, modifiers, replace_prefix=False, *, replace_suffix=False, direct=False):
    if slot not in range(1, 5) or key not in CUSTOM_KEYS or modifiers.keys() - CUSTOM_MODIFIERS.keys():
        raise ValueError("Select a custom character slot, supported key, and modifiers.")
    enabled = [name for name in CUSTOM_MODIFIERS if modifiers.get(name)]
    mask = sum(CUSTOM_MODIFIERS[name] for name in enabled)
    chord = "+".join([*enabled, key])
    usage = CUSTOM_KEYS[key]
    steps = [parameter("Custom key mapping", f"{slot:02X} {mask:02X} {usage:02X}")] if direct else [
        spec(f"Select custom character slot {slot}", f"BA11{slot:02X}"),
        Step(f"Set slot {slot} modifiers", f"%%{mask:02X}"),
        Step(f"Set slot {slot} key ({chord})", f"%%{usage:02X}"),
    ]
    if replace_prefix or replace_suffix:
        steps.append(spec("Select control-character map 0", "BA0000"))
    if replace_prefix:
        steps.append(parameter("Prefix hex", f"{slot + 3:02X}"))
    if replace_suffix:
        steps.append(parameter("Suffix hex", f"{slot + 3:02X}"))
    return steps


def save_profile(path, steps):
    path.write_text(json.dumps({"schema": 1, "target": "LW-6.01P",
                                "steps": [asdict(s) for s in steps]}, indent=2) + "\n", encoding="utf-8")


def load_profile(path):
    if path.stat().st_size > 1024**2:
        raise ValueError("Profile is larger than 1 MiB.")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema") != 1 or data.get("target") != "LW-6.01P":
        raise ValueError("Expected an LW-6.01P profile with schema 1.")
    steps = data.get("steps")
    if not isinstance(steps, list) or len(steps) > 250:
        raise ValueError("Expected a list of up to 250 barcode steps.")
    if any(not isinstance(row, dict) or set(row) != {"name", "payload"} for row in steps):
        raise ValueError("Each step needs a name and payload.")
    return [Step(**row) for row in steps]


def clock_value(value):
    if not re.fullmatch(r"[0-9]{14}", value):
        raise ValueError("Enter a local date/time as YYYYMMDDhhmmss.")
    stamp = datetime.strptime(value, "%Y%m%d%H%M%S")
    if not 2000 <= stamp.year <= 2100:
        raise ValueError("Clock year must be between 2000 and 2100.")
    return value


def number(value, limit):
    if not re.fullmatch(r"[0-9]{1,5}", value.strip()):
        raise ValueError(f"Enter a decimal integer from 0 to {limit}.")
    n = int(value)
    if n > limit:
        raise ValueError(f"Enter a decimal integer from 0 to {limit}.")
    return n


def hex_bytes(value, limit, exact=None):
    if not re.fullmatch(r"[0-9a-fA-F \t]*", value):
        raise ValueError("Use hexadecimal byte pairs, such as 1D or 01 00 04.")
    data = bytes.fromhex(value)
    if exact is not None and len(data) != exact:
        raise ValueError(f"Enter exactly {exact} hexadecimal byte(s).")
    if len(data) > limit:
        raise ValueError(f"Enter at most {limit} bytes.")
    return data


def parameter(name, value):
    if name in ("Prefix text", "Suffix text", "Prefix hex", "Suffix hex"):
        if name.endswith("hex"):
            data = hex_bytes(value, 32)
        elif len(value) <= 32 and re.fullmatch(r"[ -~]*", value):
            data = value.encode("ascii")
        else:
            raise ValueError("Enter up to 32 printable ASCII characters or use the hex field.")
        selector = "00" if name.startswith("Prefix") else "01"
        return spec(name, f"BA3E{selector}{len(data) * 2:02X}{data.hex().upper()}")
    if name in ("Strip leading characters", "Strip trailing characters"):
        selector = "03" if name.startswith("Strip leading") else "04"
        return spec(name, f"BA3E{selector}02{number(value, 0x40):02X}")
    if name == "GS replacement byte":
        return spec(name, "BA3E0202" + hex_bytes(value, 1, 1).hex().upper())
    if name == "Device name":
        if not re.fullmatch(r"[ -~]{1,16}", value) or "|" in value:
            raise ValueError("Use 1–16 printable ASCII characters. The pipe is a command delimiter.")
        return spec(name, f"BA3E05{len(value):02X}{value}")
    if name == "Custom key mapping":
        data = hex_bytes(value, 3, 3)
        if not 1 <= data[0] <= 4:
            raise ValueError("Start with slot 01–04, then add the two mapping bytes.")
        return spec(name, "BA3E0606" + data.hex().upper())
    if name == "Custom sleep ticks":
        return spec(name, f"BA18{number(value, 65535):04X}")
    if name == "Pacing value":
        return spec(name, f"BA1B{number(value, 127):02X}")
    if name == "Single keyboard event":
        data = hex_bytes(value, 2, 2)
        if 0xFF in data:
            raise ValueError("LW-6.01P rejects FF in either keyboard event byte.")
        return spec(name, "BA0D" + data.hex().upper())
    if name == "Trigger countdown value":
        return spec(name, f"BA2500{number(value, 255):02X}")
    if name == "Bluetooth key-report cutoff":
        return spec(name, f"BA2E{number(value, 255):02X}")
    if name == "Set clock":
        return spec(name, "88" + clock_value(value.strip()))
    if name == "Raw barcode":
        return Step(name, value)
    raise ValueError("Unknown parameter.")


def code128_modules(payload):
    Step("Barcode", payload)
    values = [ord(ch) - 32 for ch in payload]
    check = (START_B + sum(i * value for i, value in enumerate(values, 1))) % 103
    return "0" * 10 + "".join(
        "".join(("1" if run % 2 == 0 else "0") * int(width) for run, width in enumerate(PATTERNS[code]))
        for code in [START_B, *values, check, STOP]
    ) + "0" * 10


def qr_barcode(payload):
    try:
        import zxingcpp
    except ImportError as exc:
        raise ValueError("QR needs zxing-cpp. Install it with py -m pip install zxing-cpp.") from exc
    return zxingcpp, zxingcpp.create_barcode(payload.encode("ascii"), zxingcpp.QRCode)


def barcode_svg(payload, qr=False):
    if qr:
        zxingcpp, code = qr_barcode(payload)
        return zxingcpp.write_barcode_to_svg(code, add_quiet_zones=True)
    modules = code128_modules(payload)
    bars = " ".join(f"M{i} 0v55" for i, module in enumerate(modules) if module == "1")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {len(modules)} 55"'
            f' width="{2 * len(modules)}" height="110" role="img">'
            f'<rect width="100%" height="100%" fill="#fff"/><path d="{bars}"'
            ' transform="translate(.5 0)" stroke="#000" shape-rendering="crispEdges"/></svg>')


def print_sheet(steps, qr=False):
    sections = [
        f'<section><h2>{i}. {html.escape(s.name)}</h2>{barcode_svg(s.payload, qr)}'
        f'<p><code>{html.escape(s.payload)}</code></p></section>'
        for i, s in enumerate(steps, 1)
    ]
    return ('''<!DOCTYPE html><html lang="en"><meta charset="utf-8">
<title>LW-6.01P barcode profile</title>
<style>
body { font: 15px system-ui, sans-serif; margin: 32px auto; max-width: 760px; padding: 0 20px }
section { break-inside: avoid; border-top: 1px solid #ccc; padding: 12px 0 }
h2 { font-size: 16px; margin: 0 0 12px }
svg { max-width: 100%; height: auto; display: block }
p { overflow-wrap: anywhere }
</style><h1>LW-6.01P barcode profile</h1><p>Scan each code in the order shown.</p>'''
            + "\n".join(sections) + "</html>\n")


def image_report(data):
    digest = hashlib.sha256(data).hexdigest()
    findings = [("Identification", KNOWN_IMAGES.get(digest, "Unrecognized fingerprint")),
                ("Length", f"{len(data):,} bytes"), ("SHA-256", digest)]
    if len(data) >= 8:
        findings += [("Initial stack word", f"0x{int.from_bytes(data[:4], 'little'):08X}"),
                     ("Reset vector", f"0x{int.from_bytes(data[4:8], 'little'):08X}")]
    for marker in (b"Boot:LW-", b"SW:LW-", b"%%SpecCode", b"HID Config", b"HID Interface", b"Not Authorized"):
        at = data.find(marker)
        if at >= 0:
            match = re.match(rb"[ -~]{1,80}", data[at:])
            findings.append((f"String at 0x{at:04X}", match[0].decode("ascii")))
    return findings


def valid_record(record):
    return (len(record) == RECORD_SIZE and record[:4] == bytes.fromhex("3412AA55")
            and record[0xF0:0xF4] == bytes.fromhex("785655AA"))


def config_records(data):
    if len(data) == RECORD_SIZE:
        if not valid_record(data):
            raise ValueError("The 244-byte record has invalid signatures.")
        return [("Standalone record", data, None)]
    layouts = {
        4096: [(0, "Saved defaults", CONFIG_START)],
        8192: [(i * 512, f"Slot {i}", 0x7E000 + 512 * i) for i in range(16)],
        12288: [(0, "Saved defaults", CONFIG_START)] +
               [(4096 + i * 512, f"Slot {i}", 0x7E000 + 512 * i) for i in range(16)],
    }
    if len(data) not in layouts:
        raise ValueError("Open a 244-byte record or a 4, 8 or 12 KiB configuration-region dump.")
    rows = [(name, data[pos:pos + RECORD_SIZE], addr) for pos, name, addr in layouts[len(data)]]
    rows = [(name, record, addr) for name, record, addr in rows if valid_record(record)]
    if not rows:
        raise ValueError("No records have both LW-6.01P signatures.")
    if rows[-1][0].startswith("Slot"):
        name, record, addr = rows[-1]
        rows[-1] = (name + " (boot-selected)", record, addr)
    return rows


def verify_capture_sidecars(path, raw):
    """Cross-check the legacy raw, JSONL and HID report files without opening a device."""
    log_path = path.with_suffix(".jsonl")
    report_path = path.with_name(path.stem + ".reports.bin")
    if not log_path.is_file() or not report_path.is_file():
        return None
    if len(raw) % 16 or report_path.stat().st_size != len(raw) * 4 or log_path.stat().st_size > 1024**2:
        raise ValueError("Capture companion sizes do not match the raw dump.")
    rows = [json.loads(line) for line in log_path.read_bytes().splitlines()]
    if len(rows) != len(raw) // 16 + 2 or any(not isinstance(row, dict) for row in rows):
        raise ValueError("Unexpected capture log structure.")
    start, finish = rows[0], rows[-1]
    address = start.get("start")
    if (start.get("type") != "start" or start.get("transform") != "none" or start.get("size") != len(raw)
            or type(address) is not int or not CONFIG_START <= address < address + len(raw) <= CONFIG_END
            or start.get("end_exclusive") != address + len(raw) or start.get("block_size") != 16):
        raise ValueError("Unexpected capture log start or region.")
    if (finish.get("type") != "finish" or finish.get("status") != "complete"
            or finish.get("bytes_received") != len(raw) or finish.get("next_address") != address + len(raw)
            or finish.get("raw_sha256") != hashlib.sha256(raw).hexdigest()):
        raise ValueError("Capture log completion or SHA-256 does not match the dump.")
    reports = report_path.read_bytes()
    for i, row in enumerate(rows[1:-1]):
        offset = i * REPORT_SIZE
        expected = ("response", address + i * 16, 16, offset, REPORT_SIZE, 0)
        if tuple(row.get(key) for key in ("type", "address", "requested", "report_offset",
                                         "report_length", "status")) != expected:
            raise ValueError(f"Unexpected log entry for report {i + 1}.")
        if read_response(reports[offset:offset + REPORT_SIZE]) != raw[i * 16:(i + 1) * 16]:
            raise ValueError(f"HID report {i + 1} disagrees with the raw dump.")
    return len(rows) - 2


def gs_handling(word, selector):
    if not word & (1 << 11) or selector == 0:
        return "Suppressed on the traced UART1 path"
    named = {0xFF: "<GS>", 0xFE: "[GS]", 0xFD: "{GS}", 0xFC: "#GS#"}
    if selector in named:
        return named[selector]
    if selector >= 0x80 and word & (1 << 5):
        return "Two-byte replacement path, subject to runtime encoding state"
    if selector == 0x1D:
        return "Group Separator (0x1D)"
    return f"Byte 0x{selector:02X} enters the controller input queue"


def config_fields(record):
    word = int.from_bytes(record[4:8], "little")

    def payload(offset, count_offset):
        count = record[count_offset]
        if count > 32:
            return f"Invalid length {count}"
        data = record[offset:offset + count]
        return f"{data!r}  {data.hex(' ').upper()}"

    return [
        ("Flags +04", f"0x{word:08X}"),
        ("Enabled bits", ", ".join(str(i) for i in range(32) if (word >> i) & 1) or "None"),
        ("Transport value", str(record[8])),
        ("Keyboard layout index", f"0x{record[9]:02X}"), ("Radio preset", str(record[10])),
        ("Sound index", str(record[11])), ("Pacing value", str(record[12])),
        ("Inventory mode", str(record[13])), ("Sleep ticks", str(record[14] | record[0x6E] << 8)),
        ("GS conversion", "Enabled" if word & (1 << 11) else "Disabled"),
        ("GS replacement byte", f"{record[0x0F]:02X}"),
        ("GS handling", gs_handling(word, record[0x0F])),
        ("Prefix", payload(0x10, 0x30)), ("Suffix", payload(0x31, 0x51)),
        ("Terminator storage", record[0x52:0x56].hex(" ").upper()),
        ("Leading / trailing strip", f"{record[0x56]} / {record[0x57]}"),
        ("Device name", record[0x58:0x68].split(b"\0", 1)[0].decode("ascii", "replace")),
        ("Bluetooth mode suffix (BA50)", "Omitted" if word & (1 << 31) else "Included"),
        ("Alternate BLE keyboard profile (BA3B)", "Enabled" if word & (1 << 26) else "Disabled"),
        ("USB session routing (BA1F)", "Ignore session" if word & (1 << 21) else "Normal"),
        ("Sleep transition feedback (BA30)", "Skipped" if word & (1 << 29) else "Normal"),
        ("Linux Unicode keyboard entry (BA2F)", "Enabled" if word & (1 << 25) else "Disabled"),
        ("Escape-prefixed keyboard entry (BA42)", "Enabled" if word & (1 << 30) else "Disabled"),
        ("Trigger GPIO mode (BA1C)", str((word >> 19) & 3)),
        ("Trigger countdown value (BA25)", str(record[0x6A])),
        ("Bluetooth key-report cutoff (BA2E)", str(record[0x70]) if record[0x70] else "0 (stock cutoff 86)"),
        ("Unknown feature byte +68", f"0x{record[0x68]:02X}"),
        ("Control-character map", str(record[0x69])),
        ("Radio field 0 (BA0800)", record[0x90:0x94].hex().upper()),
        ("Radio field 1 (BA0801)", record[0x95:0x99].hex().upper()),
        ("Pairing records present", f"{sum(record[i] == 0x55 for i in (0x9A, 0xB1))} of 2"),
        ("Inventory count (+8C)", str(int.from_bytes(record[0x8C:0x90], "little"))),
        ("Inventory read / write indexes",
         f"{int.from_bytes(record[0xE8:0xEA], 'little')} / {int.from_bytes(record[0xEA:0xEC], 'little')}"),
    ]


def config_differences(reference, selected):
    old_fields = dict(config_fields(reference))
    new_fields = dict(config_fields(selected))
    rows = [(key, f"{old_fields[key]}    →    {value}") for key, value in new_fields.items()
            if value != old_fields[key]]
    for number, offset in enumerate((0x9A, 0xB1), 1):
        if reference[offset:offset + 23] != selected[offset:offset + 23]:
            rows.append((f"Pairing record {number}", "Stored data differs"))
    return rows


def restore_steps(record):
    """Recreate the subset of saved fields with known, bounded setup payloads."""
    if not valid_record(record):
        raise ValueError("Invalid saved configuration record.")
    word = int.from_bytes(record[4:8], "little")
    steps = [parameter("Custom sleep ticks", str(record[14] | record[0x6E] << 8))]
    steps.append(spec("Restore letter case", ("A5", "A3", "A4", "A6")[(word >> 8) & 3]))
    steps.append(spec("Restore character conversion", "B4" if word & (1 << 5) else "B5"))
    steps.append(spec("Restore GS conversion", "EF" if word & (1 << 11) else "EE"))
    steps.append(parameter("GS replacement byte", f"{record[0x0F]:02X}"))
    steps.append(spec("Restore pacing gate", f"BA1A{(word >> 18) & 1:02X}"))
    indexed = [
        ("Restore sound level", 11, 3, 0x94),
        ("Restore scan mode", 13, 2, 0x10),
    ]
    for name, field, maximum, first in indexed:
        if record[field] <= maximum:
            steps.append(spec(name, f"{first + record[field]:02X}"))
    if record[12] <= 127:
        steps.append(parameter("Pacing value", str(record[12])))
    for name, offset, length in (("Prefix hex", 0x10, 0x30), ("Suffix hex", 0x31, 0x51)):
        if record[length] <= 32:
            steps.append(parameter(name, record[offset:offset + record[length]].hex()))
    for name, offset in (("Strip leading characters", 0x56), ("Strip trailing characters", 0x57)):
        if record[offset] <= 0x40:
            steps.append(parameter(name, str(record[offset])))
    end_length = record[0x55]
    ending = None
    if 1 <= end_length <= 3:
        markers = {b"\0": "9F", b"\r\0": "9C", b"\n\0": "9D", b"\r\n\0": "9E", b"\t\0": "A2"}
        ending = markers.get(record[0x52:0x52 + end_length])
    if ending:
        steps.append(spec("Restore line ending", ending))
    return steps


def read_request(address, size=16):
    if not 1 <= size <= 16 or not CONFIG_START <= address < address + size <= CONFIG_END:
        raise ValueError("Read request is outside the configuration region.")
    return flash_read_packet(address, size)


def flash_read_packet(address, size):
    body = bytes.fromhex("BA3905") + address.to_bytes(4, "big") + bytes((size,))
    return (body + binascii.crc32(body).to_bytes(4, "big")).ljust(REPORT_SIZE, b"\0")


def read_response(response, size=16):
    if len(response) != REPORT_SIZE or response[:2] != b"\xBA\x39":
        raise ValueError("Unexpected HID report length or header.")
    if response[2]:
        raise ValueError(f"Scanner returned status 0x{response[2]:02X}.")
    if response[3] != size:
        raise ValueError(f"Scanner returned {response[3]} data bytes, expected {size}.")
    return response[4:4 + size]


def clock_request(value):
    return hid_command(PREFIX + "88" + clock_value(value))


def hid_command(payload):
    body = Step("USB command", payload).payload.encode("ascii")
    if len(body) > 57:
        raise ValueError("A single HID command can carry up to 57 ASCII bytes.")
    return (bytes((0xBA, 0x4B, len(body))) + body).ljust(REPORT_SIZE, b"\0")


def com_command(payload):
    body = Step("USB-COM command", payload).payload.encode("ascii")
    if len(body) > 30:
        raise ValueError("A single USB-COM command can carry up to 30 ASCII bytes.")
    return bytes.fromhex("BA04") + body


def hid_delivery(device, packet):
    if device.write(packet) != REPORT_SIZE:
        raise OSError("Short HID command write.")
    response = bytes(device.read(REPORT_SIZE, 1200))
    if len(response) != REPORT_SIZE or response[:2] != b"\xBA\x4B":
        raise OSError("The expected BA 4B HID receipt did not arrive.")
    if response[2]:
        raise OSError(f"HID status 0x{response[2]:02X}.")
    # The USB handler responds after enqueueing, before the command parser runs.
    return "HID queue receipt"


def find_com_ports():
    try:
        from serial.tools import list_ports
    except ImportError as exc:
        raise ValueError("USB-COM needs pyserial. Install it with py -m pip install pyserial.") from exc
    return [row for row in list_ports.comports() if (row.vid, row.pid) == (0x1A86, 0x7523)]


@contextmanager
def com_device(port):
    if port not in [row.device for row in find_com_ports()]:
        raise ValueError("The selected USB-COM port is unavailable. Refresh the port list.")
    from serial import Serial

    with Serial(port, baudrate=9600, timeout=0.30, write_timeout=1.2) as device:
        yield device


def com_delivery(device, packet):
    if device.write(packet) != len(packet):
        raise OSError("Short USB-COM command write.")
    response = device.read(256)
    return f"COM RX {response!r}" if response else "COM write with no reply"


def deliver_steps(device, packets, deliver, cancelled, progress):
    results = []
    for index, (name, packet) in enumerate(packets, 1):
        if cancelled():
            return results, "Cancelled before the next command."
        try:
            result = deliver(device, packet)
        except (OSError, ValueError) as exc:
            return results, f"Stopped at step {index} ({name}). It may have reached the scanner. {exc}"
        results.append(f"{index}. {name}  •  {result}")
        progress(index, len(packets))
        time.sleep(0.24)
    return results, "Finished sending."


def find_scanners():
    try:
        import hid
    except ImportError as exc:
        raise ValueError("USB needs hidapi. Install it with py -m pip install hidapi.") from exc
    if not hasattr(hid, "device"):
        raise ValueError("Install the hidapi package for the Python hid.device API.")
    found = {}
    for row in hid.enumerate(0x0581, 0x0115):
        if (row.get("interface_number"), row.get("usage_page"), row.get("usage")) == (1, 1, 0x10):
            found[row["path"]] = row
    return list(found.values())


@contextmanager
def scanner_device(path):
    import hid

    if path not in [row["path"] for row in find_scanners()]:
        raise ValueError("The selected configuration interface is unavailable. Refresh USB devices.")
    device = hid.device()
    try:
        device.open_path(path)
        yield device
    finally:
        device.close()


def read_configuration(device, cancelled, progress):
    if device.read(REPORT_SIZE, 100):
        raise ValueError("The interface already has a pending report. Reconnect before reading.")
    data = bytearray()
    for addr in range(CONFIG_START, CONFIG_END, 16):
        if cancelled():
            raise InterruptedError("Read cancelled.")
        if device.write(read_request(addr)) != REPORT_SIZE:
            raise OSError(f"Short HID write at 0x{addr:06X}.")
        response = bytes(device.read(REPORT_SIZE, 2000))
        if not response:
            raise TimeoutError(f"No HID reply at 0x{addr:06X}.")
        data.extend(read_response(response))
        if len(data) % 512 == 0:
            progress(len(data), CONFIG_END - CONFIG_START)
        time.sleep(0.01)
    return bytes(data)
