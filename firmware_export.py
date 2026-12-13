"""Read and normalize LWTEK controller firmware from the selected USB HID scanner."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
import hashlib
import json

import lwtek_core as core


BLOCK_SIZE = 16
READ_TIMEOUT_MS = 5000
READ_DELAY_SECONDS = 0.010


@dataclass(frozen=True)
class Region:
    name: str
    start: int
    end: int
    word_phase: int
    image_offset: int
    image_size: int
    image_name: str
    expected_hash: str


REGIONS = (
    Region("bootloader", 0x01001000, 0x01005000, 3, 0x031F, 13748,
           "LW-6.00B_ARM_image.bin",
           "fff4bd6729d6b3f68228b18368d8e30c561a5098f8034e3fa104247695bef02f"),
    Region("application", 0x01005000, 0x01024000, 2, 0x1BE6, 63832,
           "LW-6.01P_ARM_image.bin",
           "25afadb0ef5931f2fabc06d224b7bf37d62d79e04773ca58acc10d82bc1ec29a"),
)
TOTAL_BYTES = sum(region.end - region.start for region in REGIONS)


@dataclass(frozen=True)
class ExportResult:
    folder: Path
    manifest: dict


def read_request(address):
    if address % BLOCK_SIZE or not any(
        region.start <= address and address + BLOCK_SIZE <= region.end
        for region in REGIONS
    ):
        raise ValueError(f"Read address outside the export regions: 0x{address:08X}.")
    return core.flash_read_packet(address, BLOCK_SIZE)


def reorder_words(data, phase):
    end = len(data) - (len(data) - phase) % 4
    return data[:phase] + b"".join(data[i:i + 4][::-1] for i in range(phase, end, 4)) + data[end:]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_region(device, folder, region, record, cancelled, progress):
    part = folder / f"{region.name}.raw.partial.bin"
    raw_file = folder / f"{region.name}.raw.bin"
    total = region.end - region.start
    for_address = region.start
    try:
        with part.open("xb") as stream:
            for address in range(region.start, region.end, BLOCK_SIZE):
                for_address = address
                if cancelled.is_set():
                    raise InterruptedError("Export cancelled.")
                request = read_request(address)
                if device.write(request) != core.REPORT_SIZE:
                    raise OSError("Short HID output report.")
                reply = bytes(device.read(core.REPORT_SIZE, READ_TIMEOUT_MS))
                if not reply:
                    raise TimeoutError("The scanner did not return a HID report.")
                stream.write(core.read_response(reply, BLOCK_SIZE))
                done = address + BLOCK_SIZE - region.start
                if done == total or done % (BLOCK_SIZE * 32) == 0:
                    progress(region.name, done)
                if done < total:
                    cancelled.wait(READ_DELAY_SECONDS)
    except (OSError, ValueError) as error:
        raise type(error)(f"{region.name} at 0x{for_address:08X}: {error}") from error

    part.rename(raw_file)
    raw = raw_file.read_bytes()
    normalized = reorder_words(raw, region.word_phase)
    normalized_name = f"{region.name}.word-reordered.bin"
    (folder / normalized_name).write_bytes(normalized)
    image = normalized[region.image_offset:region.image_offset + region.image_size]
    is_reference = sha256(image) == region.expected_hash
    if is_reference:
        (folder / region.image_name).write_bytes(image)
    record.update({
        "status": "complete",
        "raw_file": raw_file.name,
        "raw_sha256": sha256(raw),
        "word_reordered_file": normalized_name,
        "word_reordered_sha256": sha256(normalized),
        "reference_match": is_reference,
        "reference_image": region.image_name if is_reference else None,
    })


def export_images(device, scanner, parent, cancelled, progress):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    folder = Path(mkdtemp(prefix=f"LWTEK-{stamp}-", dir=parent))
    records = [
        {
            "region": region.name,
            "start": f"0x{region.start:08X}",
            "end_exclusive": f"0x{region.end:08X}",
            "word_reversal_phase": region.word_phase,
            "reference_image_offset": hex(region.image_offset),
            "reference_image_size": region.image_size,
            "status": "pending",
        }
        for region in REGIONS
    ]
    manifest = {
        "device": {
            "vid_pid": "0581:0115",
            "product": scanner.get("product_string"),
            "serial": scanner.get("serial_number"),
        },
        "status": "incomplete",
        "regions": records,
    }
    preceding_bytes = 0
    try:
        if device.read(core.REPORT_SIZE, 100):
            raise OSError("An input report was already queued. Close other scanner utilities and reconnect.")
        for region, record in zip(REGIONS, records):
            record["status"] = "reading"
            read_region(device, folder, region, record, cancelled,
                        lambda name, done: progress(name, preceding_bytes + done))
            preceding_bytes += region.end - region.start
        manifest["status"] = "complete"
    except (OSError, ValueError) as error:
        manifest["error"] = str(error)
        for record in records:
            if record["status"] == "reading":
                record["status"] = "incomplete"
                for suffix in (".raw.partial.bin", ".raw.bin"):
                    file = folder / (record["region"] + suffix)
                    if file.is_file():
                        record["raw_file"] = file.name
                        record["bytes_received"] = file.stat().st_size
                        break
    finally:
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return ExportResult(folder, manifest)
