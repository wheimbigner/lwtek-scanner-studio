# LWTEK Scanner Studio

Unzip the package and run **Launch Scanner Studio.cmd** on Windows with Python 3.10 or newer. You can also run `py -3 scanner_studio.pyw` from the extracted folder. Tkinter and Code 128 previews work with a standard Windows Python installation. For HID, COM and QR support, install the optional modules in the same Python environment.

```powershell
py -3 -m pip install hidapi pyserial zxing-cpp
```

## Configure a scanner

1. In **Configure**, pick a category, setting, and value. Select **Send now** to use the scanner selected under **Direct USB commands**, or **Add to profile** to build an ordered barcode sequence.
2. Review the exact payload. For a saved profile, send it from **Direct USB commands** or use **Next code** to scan its barcodes in order. Use a QR preview or the printable sheet for payloads beyond the active USB interface's packet limit.
3. Save the profile as JSON if you want to reuse it. **Export print sheet** produces self-contained HTML with scannable barcodes.
4. Use **Firmware & scan test** to capture results returned in keyboard mode, or use **USB & snapshots** to compare saved settings. The keyboard tester shows what Windows delivers to a text control. Windows can represent CR and LF identically there.

The setup workflow exposes Enter Setup and Exit Setup as explicit steps. Whether you need them depends on the scanner's mode and the commands in the profile. Use **Save as user defaults** only when you want to replace the saved defaults. **Report clock** in this build also enters the routine that saves user defaults. **Clear stored scans** erases the scanner's inventory. A connection change can disconnect the scanner until you reconnect in the selected mode.

**Connection** includes USB-session routing, alternate BLE keyboard selection, and Bluetooth name suffixes. **Sound & power** includes sleep-transition feedback. The trigger GPIO timing and Bluetooth keyboard-report cutoff are under **Advanced**. Their labels describe the firmware behavior. Board wiring and transport-specific effects are detailed in **Command reference** and **Firmware findings.md**. Apply `BA1F01` as a separate step because it can change the route for subsequent wired commands.

### Use a custom key as a prefix

Under **Configure → Output → Custom key slot (BA11)**, select a slot and key, then check the modifiers. To prepend **Ctrl+Alt+9**, choose slot **1**, key **9**, **Ctrl**, and **Alt**. Check **Replace current prefix with this slot** and add the steps. Use a keyboard output mode, such as wired USB HID, to deliver the shortcut to the host. The example uses the top-row 9 key.

| Order | Payload | Result |
| --- | --- | --- |
| 1 | `%%SpecCodeBA1101` | Arm custom slot 1. |
| 2 | `%%05` | Store the Ctrl+Alt modifier mask. |
| 3 | `%%26` | Store HID usage 26 hex, the top-row 9 key. |
| 4 | `%%SpecCodeBA0000` | Select control-character map 0. |
| 5 | `%%SpecCodeBA3E000204` | Replace the prefix with the one-byte reference to slot 1. |

All four slots support F1–F24. Select **Replace current prefix with this slot** or **Replace current suffix with this slot** to put that shortcut before or after scan data. **Send now** uses the single `BA3E06` slot setter over USB and applies any selected affix afterward. Adding to a profile uses the scan sequence above.

To combine a shortcut with text, program the slot, select map 0, then use **Prefix hex** or **Suffix hex**. Slot references 1–4 are `04`, `05`, `06`, and `07`. For example, `04 3E 20` sets slot 1 followed by `> `. The hex editor replaces the entire selected affix. Changing the control-character map also changes how other control bytes are interpreted. A host receiving raw serial bytes may receive the control byte itself. The payloads and keyboard translation were checked against the firmware. Live keystroke delivery is untested. [AlacrityDirect prefix manual](https://alacritydirect.com/wp-content/uploads/2025/02/Wireless-Barcode-Scanner-Prefix-and-Suffix-Setting-Manual-V1.0.pdf#page=10) · [USB HID key usages](https://www.usb.org/sites/default/files/hut1_12.pdf#page=56)

## Direct USB setup commands

1. Connect by cable. On **Direct USB commands**, choose the scanner's current USB mode and refresh the interface list. For HID use the scanner's `0581:0115` configuration collection. In USB-COM mode the scanner presents `1A86:7523`, which is also used by CH340 adapters. Select the port that belongs to the scanner.
2. Try **Probe radio field** first. It sends the read-only `%%SpecCodeBA0800`, the same command whose barcode produced a radio field in the prior device test. HID returns a queue receipt. Diagnostic text can arrive separately through the scanner's active output, such as keyboard HID or COM. The utility shows serial reply bytes when received.
3. From the same tab choose **Send selected profile step** or **Send entire profile**. Check the result on the scanner and use a fresh capture where applicable. Choose single-step send for a command that re-enumerates the scanner or changes its transport, then select its new interface.

HID uses the firmware's `BA 4B length ASCII` request and allows up to 57 bytes per command. USB-COM opens the virtual port at 9600 8N1 and sends `BA 04 ASCII` with no line ending. For longer hex-only SpecCodes, the app switches to the packed `BA 05` command when the binary body fits. Select **Prefer compact COM encoding for hex SpecCodes** to use it for eligible short commands too. Compact COM supports up to 26 bytes of prefix or suffix data. Longer affixes can be rendered as barcodes. Direct delivery is based on the firmware trace and still needs a hardware test.

**Native device commands** uses the selected interface. **Read live settings** opens the running controller record and displays known fields, including the full inventory count. It is useful after a setup write, since the queue receipt precedes application and saved flash can lag behind RAM. HID also provides the radio identifier and the decoded status report with raw bytes. USB-COM provides firmware version, battery level, the low 16 bits of the inventory count, stock feedback, and internal UART forwarding. Forwarding expects exact hexadecimal bytes for the connected peripheral.

## USB and captures

- Plug in the scanner itself and choose **Refresh devices**. The utility looks for `0581:0115`, interface 1, usage page `0001`, usage `0010`. Receiver mode uses the barcode workflow.
- **Read saved settings** requests the 12 KiB configuration flash region. It presents the valid defaults and snapshots, selecting the same highest valid slot as the traced startup routine. Flash captures show persisted settings. Changes still in RAM may appear on a later capture.
- **Open capture** accepts a 12 KiB combined dump, 8 KiB snapshot region, 4 KiB saved-defaults region, valid 244-byte record, or 16-byte settings probe. If matching `.jsonl` and `.reports.bin` files are beside the raw dump, the app checks them against it. **Compare with defaults** compares the decoded fields and indicates which pairing records differ without exposing their contents. **Build restore steps** generates reviewable barcodes for supported settings. Raw captures can contain pairing information.
- **Set PC time via USB** sends the PC's current local date and time using the same HID setup-command request. It reports the firmware's queue receipt.

## Export controller firmware

Connect the scanner in wired USB HID mode. In **Firmware & scan test**, choose **Export firmware via USB HID** and select a destination. Studio auto-selects a single connected scanner. If several are connected, choose one under **USB & snapshots** first.

Studio reads the bootloader and application using the read-only HID flash command `BA 39` in the scanner's current mode. The export folder contains both raw regions, byte-order-corrected copies, and a manifest with SHA-256 checksums. When the extracted binaries match the supplied references, Studio also saves `LW-6.00B_ARM_image.bin` and `LW-6.01P_ARM_image.bin`. Other revisions retain their complete region captures. A stopped run keeps any partial data and records where it stopped.

## Evidence and coverage

The target is the LW-6.01P controller sampled here with LW-6.00B as its bootloader. Controller setup commands have barcode, HID, and USB-COM delivery options. USB HID also supports saved-settings readback. The utility provides no firmware updater or raw flash-write operation.

**Command reference** opens with **Configure commands**, using the same labels and parameter encoder as the Configure tab. Select a row to see the setting, payload or example, arguments, and firmware notes. The other views cover all 512 dispatcher slots, native USB commands, 244 record bytes, 32 flag bits, runtime fields and events, and 1,499 historical manual or vendor payloads. Source labels from other scanner models are searchable as references. Their compatibility varies. In particular, this firmware does not establish the Jooytec optical engine's programming dialect. Optical settings such as symbology enable/disable remain model-dependent. Add a selected printable manual barcode to your profile from the catalog, or enter an exact code from your scanner's manual in the raw barcode field.

Currently verified on the PC using the supplied images and recorded reports. A physical apply-and-readback run is still needed.
