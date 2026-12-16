# LWTEK Barcode Scanner Technical Reference Manual (`LW-6.01P` / `LW-6.00B`)

## 1. System Architecture & Overview

The scanner pairs an optical barcode decoder module with an ARM Thumb controller (`CPU:LW-3311`) that manages host interfaces, data formatting, offline inventory, power states, and wireless transports.

| Component | Identifier / Build | Role |
| :--- | :--- | :--- |
| **Controller Application** | `SW:LW-6.01P May 27 2024 10:36:49` (`63,832` bytes, reset `0x00000EA1`) | Scan pipeline, SpecCode parser, USB/BT/2.4 GHz transports, config & inventory |
| **Controller Bootloader** | `Boot:LW-6.00B` (`13,748` bytes, reset `0x00000831`) | Boot-target selection and USB HID / UART firmware updater |
| **Optical Decoder Engine** | `Jooytec780` (`V1.11.5[109.6.1]-Nov 27 2024Jooytec780`) | Image capture, symbology decoding, SSI parameter engine over internal UART |
| **2.4 GHz RF Transceiver** | Panchip XN297L-class (SPI, nRF24L01+ register-compatible) | Proprietary wireless link to USB dongle (`0581:011C`) |
| **Bluetooth Subsystem** | Dual-mode Classic (HID/SPP) + BLE (GATT/HID) via shared IPC RAM | Wireless host output, OTA staging, and management |

### Data Flow & Command Namespaces

```text
Optical Decoder (Jooytec780) ──[UART1 RX]──► Scan Input Queue ──► SpecCode Parser / Formatter ──► USB / BT / 2.4 GHz
Host (USB HID / USB-COM / BLE / SPP) ──────► Binary BA Dispatcher ───┘
```

Three separate command namespaces share the `BA` prefix:
* **Textual SpecCodes (`%%SpecCodeBAxx...`)**: ASCII setup strings parsed by `dispatch_speccode()` from scanned barcodes, HID `BA 4B`, or COM `BA 04`.
* **Native USB HID / OTA Reports (`0xBA <cmd> <len> ...`)**: 64-byte binary reports handled by `dispatch_usb_hid_ba_command()` (or `dispatch_firmware_update_command()` during BLE OTA).
* **Native USB-COM / Serial Commands (`0xBA <cmd> ...`)**: Framed serial packets handled by `dispatch_binary_command()` (for example, serial `BA 06` forwards bytes to internal UART0, whereas textual `%%SpecCodeBA06` controls 2.4 GHz radio test modes).

---

## 2. Memory Layout

### 2.1 SPI Flash Map

The controller accesses flash via QSPI (`flash_read`, `flash_write`, `flash_erase_sector`). Host HID updater requests (`BA 39`) map flash base `0x00000` to `0x01000000`.

| Flash Offset | Host HID Address | Size | Region | Contents / Notes |
| :--- | :--- | :--- | :--- | :--- |
| `0x00000`–`0x00FFF` | `0x01000000`–`0x01000FFF` | 4 KB | **Boot-Selector Sector** | First 3 bytes store big-endian boot target (`00 50 03` = App, `00 10 03` = Bootloader). |
| `0x01000`–`0x04FFF` | `0x01001000`–`0x01004FFF` | 16 KB | **Bootloader (`LW-6.00B`)** | Loader image + factory metadata: `0x04F90` (4-byte Unix burn time), `0x04FC0` (20-byte version string), `0x04FFC` (4-byte board/PID metadata word). |
| `0x05000`–`0x23FFF` | `0x01005000`–`0x01023FFF` | 124 KB | **Application (`LW-6.01P`)** | Active firmware (`0x05000`–`0x16FFF` programmed; `0x17000`–`0x23FFF` erased). |
| `0x24000`–`0x3FFFF` | `0x01024000`–`0x0103FFFF` | 112 KB | **Inventory / Auxiliary Spill** | Unallocated / offline inventory storage, including the 32 KiB auxiliary no-loss spill region. |
| `0x40000`–`0x67FFF` | `0x01040000`–`0x01067FFF` | 160 KB | **OTA Staging Area** | Target for `dispatch_firmware_update_command()` (max offset `0x28000`; header at `0x40000`, image payload at `0x40024`). |
| `0x7D000`–`0x7DFFF` | `0x0107D000`–`0x0107DFFF` | 4 KB | **User-Default Config** | Written by `%%SpecCode92` (`save_factory_config`). |
| `0x7E000`–`0x7FFFF` | `0x0107E000`–`0x0107FFFF` | 8 KB | **Active Config Ring** | 16 rotating 512-byte slots (`0x07E000`–`0x07FE00`) storing 244-byte `LwtekConfig` snapshots. |

### 2.2 Application SRAM, Shared IPC RAM & MMIO Map

Initial stack pointer (`SP`) is `0x10014000`.

| Address Range | Region | Key Symbols & Buffers |
| :--- | :--- | :--- |
| `0x00000000`–`0x0000F958` | **Code & Read-Only Tables** | Vector table, `str_firmware_version` (`0x1000`), `str_speccode_prefix` (`0x1908`), `flash_read_xor_table` (`0xA7F4`), `g_crc32_table` (`0xA8F4`), `battery_threshold_table` (`0xAD24`), `g_radio_rf_channel_table` (`0xADAB`), `g_radio_rf_setup_table` (`0xADEB`), GATT templates (`0xEF93`, `0xF149`), HID report descriptor (`0xF77B`). |
| `0x10000000`–`0x10004FFF` | **Bluetooth / Radio IPC RAM** | `g_bt_peer_address_raw` (`0x10000040`), `g_bt_active_link_key` (`0x10004274`), `g_ble_ipc_adv_data` (`0x100043B3`), `g_ble_ipc_scan_rsp_data` (`0x100043D3`), `g_ble_ipc_target_addr` (`0x1000450C`), `gatt_active_database` (`0x1000473B`), `g_otp_dma_shared_buf` (`0x10004ABF`), `g_ble_ipc_local_name` (`0x10004E66`), `g_bt_ipc_rssi_bcd` (`0x10004E8B`). |
| `0x10008000`–`0x10008FFF` | **Peripheral MMIO** | `WATCHDOG_REFRESH_REG` (`0x10008004`), `SYSTEM_RESET_REG` (`0x10008010`), OTP DMA regs (`0x1000800A`, `0x10008044`–`0x1000804B`), `USART0` (`0x10008052`), `USART1` (`0x10008072`), `g_gpio_pin_functions` (`0x10008080`), `PWM_CHANNELS` (`0x100080CD`), USB OTG core (`0x10008C00`–`0x10008C27`). |
| `0x10010500`–`0x1001084B` | **Runtime State** | Battery & USB/button state (`0x10010500`–`0x10010514`), `g_base_radio_address` (`0x1001051C`), `g_bluetooth_callbacks` (`0x10010524`), `g_runtime_status_word` (`0x1001055C`), `g_config_dirty` (`0x10010576`), `g_speccode_action_flags` (`0x10010610`), `g_bt_link_state` (`0x10010658`), `g_flash_scratch_buffer` (`0x1001074C`, 256 B). |
| `0x1001084C`–`0x10012A7B` | **Input Queues** | `g_scan_data_queue_buffer` (`0x1001084C`, 8,192 B), `g_command_data_queue_buffer` (`0x1001284C`, 512 B), `g_input_queues[2]` (`0x10012A4C`). |
| `0x10012A7C`–`0x10012B6F` | **Active Configuration** | 244-byte `LwtekConfig` record (`g_config`). |
| `0x10012B70`–`0x10013750` | **Driver & Transport Buffers** | 2.4 GHz radio packet buffers (`0x10012B70`–`0x10012C41`), `g_speccode_buffer` (`0x10012C42`, 70 B), `g_active_keyboard_mapping` (`0x10012CC2`), USART TX/RX buffers (`0x10012FEA`, 64 B each), `g_usb_otg_dev` (`0x100131D0`), `g_usb_hid_report_buffer` (`0x100136B8`, 64 B), `g_ch34x_register_cache` (`0x10013738`). |
| `0xE000E000`–`0xE000EDFF` | **ARM Cortex-M SCS** | SysTick (`0xE000E010`), NVIC (`0xE000E100`), SCB (`0xE000ED00`). |

---

## 3. Configuration Storage (`LwtekConfig`)

### 3.1 Persistence Model
* **Live RAM Record**: 244 bytes (`0xF4`) at `0x10012A7C`, framed by little-endian signatures `0x55AA1234` (`+0x00`) and `0xAA555678` (`+0xF0`).
* **Automatic Snapshots**: Modifying settings sets `g_config_dirty = 1` (`0x10010576`). During idle ticks or before software sleep, `compare_saved_running_config()` diffs RAM against the current flash slot (`g_config_slot_index` at `0x10010577`) and writes changes to the next 512-byte slot in `0x07E000`–`0x07FFFF`.
* **User Defaults**: `%%SpecCode92` writes RAM to `0x07D000` (`save_factory_config`). `%%SpecCode93` reloads defaults (`initialize_factory_config`).

### 3.2 `LwtekConfig` Layout (`0x10012A7C`, 244 Bytes)

| Offset | RAM Addr | Size | Field | Writers / Description |
| :--- | :--- | :--- | :--- | :--- |
| `0x00` | `0x10012A7C` | 4 | `record_signature` | Magic header `0x55AA1234` (LE) |
| `0x04` | `0x10012A80` | 4 | `configuration_flags` | 32-bit packed option bitfield (Section 3.3) |
| `0x08` | `0x10012A84` | 1 | `transport_mode` | `0`=Dongle, `1`=BT HID, `2`=BT SPP, `3`=BT BLE, `8`=BLE HID, `9`=Virtual BT (`A8`–`AF`, `EA`) |
| `0x09` | `0x10012A85` | 1 | `keyboard_layout` | Layout index `0x00`–`0x2E` (`40`–`6E`; `0x0C`=Russian) |
| `0x0A` | `0x10012A86` | 1 | `rf_tx_power_preset` | 2.4 GHz TX power preset index `0`–`7` (`80`–`87`) |
| `0x0B` | `0x10012A87` | 1 | `sound_level` | Buzzer volume index `0`–`3` (`94`–`97`) |
| `0x0C` | `0x10012A88` | 1 | `custom_pacing` | Inter-character pacing value `0`–`127` (`B0`–`B3`, `BA1B`) |
| `0x0D` | `0x10012A89` | 1 | `scan_storage_mode` | `0`=Live (`10`), `1`=Manual Inventory (`11`), `2`=Auto/No-Loss (`12`) |
| `0x0E` | `0x10012A8A` | 1 | `inactivity_timeout_low` | Sleep countdown low byte (`30`–`36`, `BA18`) |
| `0x0F` | `0x10012A8B` | 1 | `gs_replacement` | ASCII `0x1D` replacement byte (`0x00`=discard, `0x1D`=literal, `0xFC`=`#`, `0xFD`=`{}`, `0xFE`=`[]`, `0xFF`=`<GS>`) |
| `0x10` | `0x10012A8C` | 32 | `formatting.prefix_data` | Prefix byte array (`9A`, `BA3E00`) |
| `0x30` | `0x10012AAC` | 1 | `formatting.prefix_length` | Prefix length (`0`–`32`) |
| `0x31` | `0x10012AAD` | 32 | `formatting.suffix_data` | Suffix byte array (`9B`, `BA3E01`) |
| `0x51` | `0x10012ACD` | 1 | `formatting.suffix_length` | Suffix length (`0`–`32`) |
| `0x52` | `0x10012ACE` | 3 | `formatting.terminator_data` | Terminator sequence (`9C`–`9F`, `A2`) |
| `0x55` | `0x10012AD1` | 1 | `formatting.terminator_length` | Terminator length (`1`=none, `2`=1-byte+NUL, `3`=CRLF+NUL) |
| `0x56` | `0x10012AD2` | 1 | `formatting.leading_char_trim_count` | Leading characters stripped (`A0`, `BA3E03`) |
| `0x57` | `0x10012AD3` | 1 | `formatting.trailing_char_trim_count` | Trailing characters stripped (`A1`, `BA3E04`) |
| `0x58` | `0x10012AD4` | 16 | `configured_device_name` | Bluetooth base name (`EC`, `BA3E05`) |
| `0x68` | `0x10012AE4` | 1 | `reserved_flag_fa_fb` | Unresolved byte written by `FA` (`0`) / `FB` (`1`) |
| `0x69` | `0x10012AE5` | 1 | `control_char_map_index` | Control-character map `0`–`4` (`BA00`) |
| `0x6A` | `0x10012AE6` | 1 | `timed_scan_raw` | Timed-scan duration raw byte (`BA2500xx`; ticks = `floor(val * 50 / 8)`) |
| `0x6B`–`0x6D` | `0x10012AE7` | 3 | `reserved_6b[3]` | Reserved / unmapped |
| `0x6E` | `0x10012AEA` | 1 | `inactivity_timeout_high` | Sleep countdown high byte (`30`–`36` clear to `0`, `BA18`; `0x00FF` = never sleep) |
| `0x6F` | `0x10012AEB` | 1 | `dongle_status_aux_byte` | Optional trailing dongle status byte `0x00`–`0x60` (`BA1D`, gated by bit 13) |
| `0x70` | `0x10012AEC` | 1 | `bt_report_cutoff` | BT keyboard report quality/RSSI cutoff (`BA2E`; `0` falls back to `86`) |
| `0x71`–`0x73` | `0x10012AED` | 3 | `reserved_71[3]` | Reserved / unmapped |
| `0x74` | `0x10012AF0` | 8 | `custom_key_slots[4]` | Four 2-byte `{modifier, usage}` pairs (`BA11`, `BA3E06`); bound to `0x04`–`0x07` in Map 0 |
| `0x7C`–`0x83` | `0x10012AF8` | 8 | `reserved_7c[8]` | Reserved / inventory metadata |
| `0x84` | `0x10012B00` | 4 | `inventory_write_address` | Current flash write pointer for stored scans |
| `0x88` | `0x10012B04` | 4 | `inventory_bytes_stored` | Total inventory bytes stored |
| `0x8C` | `0x10012B08` | 4 | `inventory_count` | 32-bit stored barcode count (reported by `17` and COM `BA 0A 00 03`) |
| `0x90` | `0x10012B0C` | 5 | `radio_record_a` | 4-byte 2.4 GHz dongle link address + 1-byte sum checksum (`BA05`, `BA0800`, `BA5200`) |
| `0x95` | `0x10012B11` | 5 | `radio_record_b` | 4-byte BT advertising/control field + 1-byte checksum (`BA 31`, `BA0801`, `BA5201/02`) |
| `0x9A` | `0x10012B16` | 23 | `bt_pairing_general` | Marker (`0x55`/`0xFF`), 6-byte peer addr (`+0x9B`), 16-byte link key (`+0xA1`) |
| `0xB1` | `0x10012B2D` | 23 | `bt_pairing_hid` | Marker (`0x55`/`0xFF`), 6-byte peer addr (`+0xB2`), 16-byte link key (`+0xB8`) |
| `0xC8` | `0x10012B44` | 4 | `production_timestamp_be` | Big-endian 32-bit Unix production timestamp (`3902`) |
| `0xCC` | `0x10012B48` | 28 | `production_information` | Up to 28-byte ASCII product info string (`3902`) |
| `0xE8`–`0xEB` | `0x10012B64` | 4 | `aux_storage_state` / `saved` | Auxiliary no-loss flash storage state words |
| `0xEC`–`0xEF` | `0x10012B68` | 4 | `reserved_ec[4]` | Reserved / unmapped |
| `0xF0` | `0x10012B6C` | 4 | `record_end_signature` | Magic trailer `0xAA555678` (LE) |

### 3.3 Packed `configuration_flags` Bitfield (`g_config + 0x04`)

Fallback factory default value: `0x0000085D`.

| Bit | Mask | Flag Name | Writers | Behavior |
| :--- | :--- | :--- | :--- | :--- |
| `0` | `0x00000001` | `CFG_VIBRATION_ENABLED` | `76` (0), `77` (1) | Enables vibration motor on GPIO 2. |
| `2` | `0x00000004` | `CFG_ALTERNATE_FEEDBACK_PATTERN` | `28` (0), `29` (1) | Offsets feedback pattern ID (scanner head vs. master MCU tone). |
| `3` | `0x00000008` | `CFG_DOUBLE_PRESS_KEYBOARD` | `7A` (0), `7B` (1) | Enables double-press trigger to toggle on-screen keyboard. |
| `4` | `0x00000010` | `CFG_BUZZER_PITCH_SELECT` | `7D` (0), `7C` (1) | `0`=2.7 kHz (PWM 8888/8000), `1`=2 kHz (PWM 12000/9600). |
| `5` | `0x00000020` | `CFG_UTF_ENCODING_SELECT` | `B5` (0), `B4` (1) | `0`=GBK/Code Page, `1`=UTF/Unicode conversion path. |
| `6` | `0x00000040` | `CFG_LONG_PRESS_BT_SEARCH` | `78` (0), `79` (1) | Enables ~8-second trigger hold for BT HID pairing. |
| `7` | `0x00000080` | `CFG_SPP_ANDROID_INPUT` | `AB` (0), `AD` (1) | Android input option on BT SPP path (cleared by `BA1301`/`BA1302`). |
| `8` | `0x00000100` | `CFG_CONVERT_UPPER_TO_LOWER` | `A3`/`A6` (1), `A4`/`A5` (0) | Converts `A`–`Z` to `a`–`z` (with bit 9 = swap case). |
| `9` | `0x00000200` | `CFG_CONVERT_LOWER_TO_UPPER` | `A4`/`A6` (1), `A3`/`A5` (0) | Converts `a`–`z` to `A`–`Z`. |
| `10` | `0x00000400` | `CFG_RAW_DATA_TRANSPORT` | `A8`–`AC`/`EA` (0), `A7`/`AE`/`AF` (1) | Enables USB Virtual COM (`1A86:7523`) / raw transport; restarts USB. |
| `11` | `0x00000800` | `CFG_GS_CONVERSION_ENABLED` | `EE` (0), `EF`/`BA31` (1) | Enables Group Separator (`0x1D`) substitution via `gs_replacement`. |
| `12` | `0x00001000` | `CFG_RUSSIAN_KOI8R` | `BA14` (`00`/`01`) | Russian layout (`0x0C`) Cyrillic mapping: `0`=CP1251, `1`=KOI8-R. |
| `13` | `0x00002000` | `CFG_DONGLE_AUX_STATUS_BYTE` | `AE` (0), `A7` (1) | Includes `dongle_status_aux_byte` (`BA1D`) in dongle status packet. |
| `14` | `0x00004000` | `CFG_TIMESTAMP_BEFORE_PREFIX` | `C1` (1), `C0`/`C2` (0) | Prepends RTC timestamp before barcode prefix. |
| `15` | `0x00008000` | `CFG_TIMESTAMP_AFTER_SUFFIX` | `C2` (1), `C0`/`C1` (0) | Appends RTC timestamp after barcode suffix. |
| `16` | `0x00010000` | `reserved_flag_16` | `F8` (0), `F9` (1) | Unresolved persistent flag. |
| `18` | `0x00040000` | `CFG_CUSTOM_PACING_ENABLED` | `BA1A` (`00`/`01`) | Gates custom wireless pacing (`custom_pacing`). |
| `19`–`20` | `0x00180000` | `CFG_BUTTON_MODE_MASK` | `BA1C` (`00`/`01`) | Trigger scan mode: `0`=Hold-to-scan, `1`=Timed scan after release. |
| `21` | `0x00200000` | `CFG_SUPPRESS_USB_SESSION` | `BA1F` (`00`/`01`) | Clears `g_usb_session_active` in main loop (permits wireless/pairing while cabled). |
| `23` | `0x00800000` | `reserved_flag_23` | `BA26` (`00`/`01`) | Unresolved persistent flag. |
| `25` | `0x02000000` | `CFG_LINUX_UNICODE` | `BA2F` (`00`/`01`), `BA4201` (0) | Enables Linux `Ctrl+Shift+U` + 4 hex digits + `Enter` Unicode entry. |
| `26` | `0x04000000` | `CFG_ALTERNATE_BLE_HID` | `BA3B` (`00`/`01`) | Redirects `AA`/`EA`/long-press BT HID transitions to `TRANSPORT_BLE_HID` (mode 8). |
| `29` | `0x20000000` | `CFG_SUPPRESS_SLEEP_FEEDBACK` | `BA30` (`00`/`01`) | Skips sleep feedback pattern `0x0B` and its 31-tick wait. |
| `30` | `0x40000000` | `CFG_ESCAPE_PREFIX_ENTRY` | `BA42` (`00`/`01`) | Enables Escape-prefixed 4-nibble entry (clears bit 25 when enabled). |
| `31` | `0x80000000` | `CFG_DISABLE_BT_NAME_SUFFIX` | `BA50` (`00`/`01`) | `0`=append mode suffix (`HID`, `spp`, `BLE`, `HG`), `1`=omit suffix. |

---

## 4. Complete SpecCode Reference

### 4.1 Syntax & Parsing Rules
* **Prefix**: Commands begin with `%%SpecCode` followed by a 2-digit uppercase hex opcode (`00`–`FF`) and optional arguments.
* **Pipe Chaining**: Multiple commands can be chained with `|` (e.g., `%%SpecCodeBA3E0202F9|92`).
* **Literal Tokens**: `%%EnterSet` maps to `0xFE`; `%%ExitSet` maps to `0xFD`.
* **Multi-Barcode Setup**: Legacy commands (`9A`, `9B`, `A0`, `A1`, `BA11`, `EF`) arm a state machine and consume subsequent `%%xx` hex-byte barcodes.
* **Dongle Gate**: When `transport_mode == TRANSPORT_DONGLE` and `g_runtime_transport_state == 0`, `dispatch_speccode()` rejects commands (`SPECCODE_REJECTED`) and resets the inactivity timer.

### 4.2 Base SpecCodes (`0x10`–`0xFE`)

Unlisted opcodes fall through to `SPECCODE_REJECTED`.

| Opcode | Arguments | Action / Firmware Behavior |
| :--- | :--- | :--- |
| `10` | — | **Immediate (Live) Mode** (`scan_storage_mode = 0`). Resets queues and auxiliary storage. |
| `11` | — | **Manual Inventory Mode** (`scan_storage_mode = 1`). Stores scans in flash. |
| `12` | — | **Automatic / No-Loss Mode** (`scan_storage_mode = 2`). Spills offline backlog to flash and auto-replays when connected. |
| `15` | — | **Report Battery Level**: Outputs `Battery: <nnn>%\r` on the active scan route. |
| `16` | — | **Upload Inventory**: Triggers `SPECCODE_ACTION_INVENTORY_UPLOAD` (`0x04`) and resets input queues. |
| `17` | — | **Report Inventory Count**: Outputs formatted 32-bit `inventory_count`. |
| `18` | — | **Clear Inventory**: Erases inventory flash and zeros counters. |
| `1A` | — | **Toggle On-Screen Keyboard**: Sends BT HID auxiliary key (`send_bt_hid_aux_key`). |
| `1B` | — | **Report RTC Clock**: Outputs 20-byte formatted RTC timestamp + configured terminator. |
| `1C` | — | **Keepalive / No-Op**: Commits config and refreshes inactivity timer. |
| `28` / `29` | — | Clear (`28`) or Set (`29`) `CFG_ALTERNATE_FEEDBACK_PATTERN`. |
| `30`–`35` | — | **Sleep Presets** (high byte cleared to `0`): `30`=`3` (30s), `31`=`6` (1m), `32`=`12` (2m), `33`=`30` (5m), `34`=`59` (10m), `35`=`178` (30m). |
| `36` | — | **Never Sleep**: Sets timeout to `0x00FF`. |
| `38` | — | **Sleep Immediately**: Sets `SPECCODE_ACTION_EXPIRE_INACTIVITY_TIMER` (`0x02`). |
| `39` | Optional suffix | **Version & Diagnostics**: Prints `SW:LW-6.01P May 27 2024 10:36:49\r` + flash `0x4FC0` (20 B). Suffixes:<br>• `3901`: Adds `Burn:` + Unix timestamp from flash `0x4F90`.<br>• `3902`: Adds `Production time:` (`production_timestamp_be`) and `Information:` (`production_information`).<br>• `39035A`: Adds `CPU:LW-3311`.<br>• `3904AA`: Adds `Internal flash: <N>KB`. |
| `40`–`6E` | — | **Keyboard Layout (`0`–`46`)**: Writes `opcode & 0x3F` to `keyboard_layout` and reloads mapping (`40`=US, `41`=DE, `42`=FR, `43`=ES, `44`=IT, `45`=JP, `46`=Intl, `49`=UK, `4C`=RU, etc.). |
| `76` / `77` | — | Disable (`76`) or Enable (`77`) vibration. |
| `78` / `79` | — | Disable (`78`) or Enable (`79`) 8-second long-press BT HID search. |
| `7A` / `7B` | — | Disable (`7A`) or Enable (`7B`) double-press on-screen keyboard toggle. |
| `7C` / `7D` | — | Select buzzer pitch: `7C`=2 kHz, `7D`=2.7 kHz. |
| `80`–`87` | — | **2.4 GHz Radio Power Preset (`0`–`7`)**: Writes `opcode - 0x80` to `rf_tx_power_preset` and applies `RF_SETUP`. |
| `88` | `YYYYMMDDhhmmss` | **Set RTC Clock**: 14 decimal digits (year `2000`–`2100`). Converts to BCD and writes RTC registers. |
| `92` | — | **Save User Defaults & Reload**: Writes `0x07D000`, then executes `93`. |
| `93` | — | **Restore Defaults**: Reloads factory/user defaults, rebuilds keyboard/GS tables, restarts changed transports. |
| `94`–`97` | — | **Buzzer Volume**: `94`=Mute (`0`), `95`=Low (`1`), `96`=Medium (`2`), `97`=High (`3`). |
| `99` | — | **Enter Pairing Mode**: Rejected if `g_usb_session_active != 0`. Starts pairing for active BT/Virtual BT or dongle mode. |
| `9A` / `9B` | Follow-up `%%xx` | **Set Prefix (`9A`) / Suffix (`9B`)**: Clears length and arms affix capture. |
| `9C`–`9F`, `A2` | — | **Terminator**: `9C`=CR, `9D`=LF, `9E`=CRLF, `9F`=None, `A2`=Tab. |
| `A0` / `A1` | Follow-up `%%xx` | **Strip Leading (`A0`) / Trailing (`A1`) Chars**: Arms strip-count capture. |
| `A3`–`A6` | — | **Case Conversion**: `A3`=Lowercase, `A4`=Uppercase, `A5`=Preserve, `A6`=Swap case. |
| `A7` | — | Sets `CFG_DONGLE_AUX_STATUS_BYTE` and `CFG_RAW_DATA_TRANSPORT`, switches to Dongle/Virtual BT & restarts USB. |
| `A8` | — | **Select 2.4 GHz Dongle Mode** (`TRANSPORT_DONGLE = 0`): Disables BT, enables SPI radio, clears raw USB flag. |
| `A9` | — | **Select Virtual Bluetooth** (`TRANSPORT_VIRTUAL_BT = 9`): Clears raw USB-COM flag. |
| `AA` | Optional `00`–`02` | **Select Bluetooth HID**: Selects `TRANSPORT_BT_HID` (`1`), or `TRANSPORT_BLE_HID` (`8`) if `arg == 01` or `BA3B` is enabled. |
| `AB` | — | **Select Bluetooth SPP** (`TRANSPORT_BT_SPP = 2`): Clears `CFG_SPP_ANDROID_INPUT`. |
| `AC` | — | **Select Bluetooth BLE** (`TRANSPORT_BT_BLE = 3`): Loads `s321` GATT profile. |
| `AD` | — | **Select Bluetooth SPP (Android Input)** (`TRANSPORT_BT_SPP = 2`): Sets `CFG_SPP_ANDROID_INPUT`. |
| `AE` | — | **Select USB Virtual COM**: Clears `CFG_DONGLE_AUX_STATUS_BYTE`, sets `CFG_RAW_DATA_TRANSPORT`, restarts USB as `1A86:7523`. |
| `AF` | — | **Select Virtual Bluetooth + USB-COM**: Sets `TRANSPORT_VIRTUAL_BT` (`9`) and `CFG_RAW_DATA_TRANSPORT`, restarts USB. |
| `B0`–`B3` | — | **Pacing Presets**: `B0`=`0`, `B1`=`10`, `B2`=`30`, `B3`=`100` (decimal, stored in `custom_pacing`). |
| `B4` / `B5` | — | Select UTF (`B4`) or GBK (`B5`) encoding mode. |
| `BA` | Subaddress | **Extended Command Family** (Section 4.3). |
| `C0`–`C2` | — | **Timestamp Position**: `C0`=Off, `C1`=Before prefix, `C2`=After suffix. |
| `EA` | — | **Quick Bluetooth HID Pairing**: Switches to BT HID (`1`) or BLE HID (`8` if `BA3B` set), enters pairing (`g_bt_setup_state = 3`), sets `SCAN_STORAGE_LIVE`. |
| `EC` / `ED` | — | `EC`: Arms next-scan device-name capture. `ED`: Outputs `configured_device_name` + `\r`. |
| `EE` / `EF` | — | `EE`: Disables GS conversion and clears `gs_replacement`. `EF`: Enables GS conversion and arms next-scan replacement byte capture. |
| `F8` / `F9` | — | Clear (`F8`) or Set (`F9`) `reserved_flag_16`. |
| `FA` / `FB` | — | Write `0` (`FA`) or `1` (`FB`) to `reserved_flag_fa_fb`. |
| `FD` / `FE` | — | `FD` (`%%ExitSet`): Sets `g_config_session_active = 1`. `FE` (`%%EnterSet`): Clears `g_config_session_active`, saves modified config, clears `g_config_dirty`. |

### 4.3 Extended `BA` SpecCodes (`%%SpecCodeBA<subaddr><args>`)

All 29 active `BA` subaddress handlers in `LW-6.01P`:

| Subaddr | Exact Syntax | Arguments & Firmware Behavior |
| :--- | :--- | :--- |
| `BA00` | `%%SpecCodeBA00<mm>` | **Control-Character Map (`00`–`04`)**: Writes `control_char_map_index` and reloads keyboard map. Map `00` binds custom key slots 1–4 to `0x04`–`0x07`. |
| `BA05` | `%%SpecCodeBA05<aaaaaaaa>` | **Set 2.4 GHz Dongle Link Address**: 4 hex bytes written to `radio_record_a.identifier` with recalculated checksum; switches to `TRANSPORT_DONGLE` and resets radio. |
| `BA06` | `%%SpecCodeBA06<ss><vv>` | **2.4 GHz Radio Test & Channel Control**: Switches to `TRANSPORT_DONGLE`.<br>• `00 00`: Exit test submode (`g_radio_link_state = 0`).<br>• `00 01` / `00 02`: Enter test submode 1 (transmits `A5 A5 A5 A5` every 8th pass) or 2; sets `RF_CH` to `0x28` (40).<br>• `01 00` / `01 01`: Disable/enable channel sweep (wraps `70`→`10`).<br>• `02 <ch>`: Write RF channel `00`–`50` (0–80 dec) directly to register `0x25`. |
| `BA08` | `%%SpecCodeBA08<ss>` | **Query Radio / BT Identifiers**: `00`=`radio_record_a.identifier` (4 B), `01`=`radio_record_b.identifier` (4 B), `02`=`g_base_radio_address` (6 B), `03`=`g_base_radio_address` with last byte `+ 1` (6 B). |
| `BA0D` | `%%SpecCodeBA0D<mm><uu>` | **Inject Single HID Keystroke**: Modifier `mm` + HID usage `uu` (`FF` rejected). Queues press + release on USB HID, BT HID, or 2.4 GHz dongle (e.g., `BA0D0068` = `F13`). |
| `BA0E` | `%%SpecCodeBA0EAA` | **Reboot to Bootloader (`LW-6.00B`)**: Requires magic `AA`. Schedules deferred boot-target switch to `0x00001003` and resets. |
| `BA11` | `%%SpecCodeBA11<ss>` | **Arm Custom Key Slot (`01`–`04`)**: Consumes two follow-up barcodes: `%%MM` (modifier `00`–`07`) and `%%KK` (HID usage). |
| `BA13` | `%%SpecCodeBA13<xx>AA55` | **Service / OTA Transport Switch** *(20 chars total; selector `xx` precedes `AA55`)*:<br>• **`BA1300AA55`**: Restores backed-up transport/flags and **erases inventory**.<br>• **`BA1301AA55`**: Backs up transport (`\| 0x80`), switches to `TRANSPORT_BT_SPP` (`2`), reinitializes BT, and **clears inventory**.<br>• **`BA1302AA55`**: Backs up transport (`\| 0x40`, `SAVED_TRANSPORT_UPDATE_SESSION`), switches to `TRANSPORT_BT_BLE` (`3`), and reinitializes BT. Bit 6 (`0x40`) routes incoming BLE GATT commands to the OTA firmware updater. |
| `BA14` | `%%SpecCodeBA14<xx>` | **Russian Cyrillic Code Page (`00`/`01`)**: `00`=CP1251, `01`=KOI8-R (layout `0x0C`). |
| `BA16` | `%%SpecCodeBA16<mm><12-hex>` | **Direct BT Peer Pairing**: Requires `g_usb_session_active == 0`. Mode `00`=BT HID, `01`=BT SPP, plus 6-byte peer address (stored reversed in `g_bt_setup_data[5..0]`). |
| `BA18` | `%%SpecCodeBA18<hh><ll>` | **Custom 16-bit Sleep Timeout**: High byte `hh`, low byte `ll` (`00FF` rejected). |
| `BA1A` | `%%SpecCodeBA1A<xx>` | **Custom Pacing Gate (`00`/`01`)**: Clears/sets `CFG_CUSTOM_PACING_ENABLED`. |
| `BA1B` | `%%SpecCodeBA1B<vv>` | **Custom Pacing Delay (`00`–`7F`)**: Writes `0`–`127` to `custom_pacing`. |
| `BA1C` | `%%SpecCodeBA1C<xx>` | **Trigger Scan Mode (`00`/`01`)**: `00`=Hold-to-scan, `01`=Timed scan after release. |
| `BA1D` | `%%SpecCodeBA1D<vv>` | **Dongle Status Aux Byte (`00`–`60`)**: Writes `dongle_status_aux_byte` (gated by `A7`/`AE`). |
| `BA1E` | `%%SpecCodeBA1E<len><hex...>` | **Internal UART Pass-Through**: `len` = `01`–`10` (1–16 bytes) + `len * 2` hex chars. Transmits raw bytes via `USART0` TX. |
| `BA1F` | `%%SpecCodeBA1F<xx>` | **Suppress USB Session (`00`/`01`)**: Sets/clears `CFG_SUPPRESS_USB_SESSION`. |
| `BA25` | `%%SpecCodeBA2500<vv>` | **Timed Scan Duration (`00`–`FF`)**: Writes `timed_scan_raw` (ticks = `floor(vv * 50 / 8)`). |
| `BA26` | `%%SpecCodeBA26<xx>` | **Reserved Flag 23 (`00`/`01`)**: Clears/sets `reserved_flag_23`. |
| `BA2E` | `%%SpecCodeBA2E<vv>` | **BT Keyboard Report Cutoff (`00`–`FF`)**: Writes `bt_report_cutoff` (`00` defaults to `86`). |
| `BA2F` | `%%SpecCodeBA2F<xx>` | **Linux Unicode Entry (`00`/`01`)**: Clears/sets `CFG_LINUX_UNICODE`. |
| `BA30` | `%%SpecCodeBA30<xx>` | **Suppress Sleep Feedback (`00`/`01`)**: Clears/sets `CFG_SUPPRESS_SLEEP_FEEDBACK`. |
| `BA31` | `%%SpecCodeBA31` | **Enable `<GS>` Substitution**: Sets `CFG_GS_CONVERSION_ENABLED` and `gs_replacement = 0xFF`. |
| `BA3B` | `%%SpecCodeBA3B<xx>` | **Prefer Alternate BLE HID (`00`/`01`)**: Clears/sets `CFG_ALTERNATE_BLE_HID`. |
| `BA3E` | `%%SpecCodeBA3E<sel><len><data>` | **Direct Formatting / Slot Setter** (`len` = hex char count for hex selectors, max `0x40`; byte count for `05`, max `0x10`):<br>• `00`/`01`: Prefix / Suffix hex bytes (`length = len / 2`).<br>• `02`: `gs_replacement` (`len = 02`).<br>• `03`/`04`: Leading / Trailing strip count (`len = 02`).<br>• `05`: Literal ASCII `configured_device_name` (≤16 B).<br>• `06`: Custom key slot (`len = 06`): `<slot 01-04><mod><usage>`. |
| `BA42` | `%%SpecCodeBA42<xx>` | **Escape-Prefixed Entry (`00`/`01`)**: Clears/sets `CFG_ESCAPE_PREFIX_ENTRY`; enabling clears `CFG_LINUX_UNICODE`. |
| `BA44` | `%%SpecCodeBA44<ss><dddddddd>` | **Temporary BLE Advertising**: If `ss == 00` while active, restores previous transport. Otherwise (when USB session clear and `ss` in `00`–`04`), stages 4 hex bytes into `g_bt_setup_data[0..3]`, switches to `TRANSPORT_BT_BLE`, and advertises them. |
| `BA50` | `%%SpecCodeBA50<xx>` | **Bluetooth Name Mode Suffix (`00`/`01`)**: `00`=include suffix (`HID`/`spp`/`BLE`/`HG`), `01`=omit suffix. |
| `BA52` | `%%SpecCodeBA52<ss>` | **Reset Radio Records / Clear BT Peer**: `00` resets `radio_record_a` to `FF FE FA 00 00`; `01`/`02` reset `radio_record_b`; `03` zeros `bt_pairing_hid.peer_address`; `04` zeros `bt_pairing_general.peer_address`. |

---

## 5. USB Stack, HID & USB-COM Event Handlers

### 5.1 USB Descriptors & Enumeration
* **USB HID Mode (`CFG_RAW_DATA_TRANSPORT == 0`)**: Enumerates as `0581:0115` with static serial `00000000011C`.
  * **Interface 0**: Boot Keyboard HID collection (usage max `0x90`, covering `F13`–`F24`).
  * **Interface 1**: Vendor configuration collection (Usage Page `0x0001`, Usage `0x0010`, Report ID `0xBA`, 64-byte Interrupt OUT `0x03` / IN `0x83`).
* **USB Virtual COM Mode (`CFG_RAW_DATA_TRANSPORT == 1`)**: Enumerates as CH34x-compatible `1A86:7523` (`USB2.0-Serial`) with 32-byte Bulk OUT `0x02` / IN endpoints. Emulates CH34x vendor control requests (`0x20`, `0x21`, `0x5F`, `0x95`, `0x9A`, `0xA1`, `0xA4`) in firmware via `USBD_VendorReq()`.

### 5.2 Cooperative Event Loop (`process_usb_events`)

1. Calls `service_usb_ep0_rx()` to service EP0 control transfers.
2. When `g_usb_hid_rx_ready != 0`, invokes `dispatch_usb_hid_ba_command()` in-place on `g_usb_hid_report_buffer`; if a nonzero response length is returned, transmits a 64-byte packet on EP `0x83`.
3. When `g_boot_target_change_pending != 0` (set by `%%SpecCodeBA0EAA` or HID `BA 4A`), validates the target flash header, disables the watchdog and USB controller, updates the 3-byte boot selector at flash `0x000000` (erasing sector 0 if needed), and triggers a hardware reset (`SYSTEM_RESET_REG = 3`).

### 5.3 Native USB HID `0xBA` Dispatcher (`dispatch_usb_hid_ba_command`)

* **Request (`LwtekBaRequest`, 64 B)**: `[0]=0xBA` | `[1]=cmd` | `[2]=len` | `[3..3+len-1]=payload` | `[3+len..3+len+3]=CRC-32 (BE)`
* **Response (`LwtekBaResponse`, 64 B padded)**: `[0]=0xBA` | `[1]=cmd` | `[2]=status (0=OK, 1=ERR)` | `[3]=len` *(optional)* | `[4..]=payload`
* **CRC-32**: IEEE 802.3 CRC-32 (`g_crc32_table` at `0xA8F4`) over `[0..len+2]`, enforced on commands `0x37`, `0x38`, `0x39`, `0x47`, `0x48`, `0x49`, and `0x4A`.

| Command | CRC-32 | Arguments | Response Len | Behavior |
| :--- | :---: | :--- | :--- | :--- |
| `BA 30` | No | — | `18` (`len=14`) | Returns `g_base_radio_address` (6 B, bytes 0 & 5 `+1`), constant `0x002A002F` (4 B LE), and `radio_record_b.identifier` (4 B). |
| `BA 31` | No | 4-byte metadata | `3` | Copies 4 bytes into `g_config.radio_record_b`. |
| `BA 37` | Yes | 4-byte BE flash addr | `3` | Erases 4 KB sector (`0x05000`–`0x7FFFF` only). |
| `BA 38` | Yes | 4-byte BE addr + data | `3` | Programs `len - 4` bytes to flash (`0x05000`–`0x7FFFF` only). |
| `BA 39` | Yes | 4-byte BE addr + 1-byte `len` | `len + 4` | Reads `len` bytes from flash. Addresses `0x01000`–`0x23FFF` are XORed with `flash_read_xor_table[addr & 0xFF]`; all other ranges are plaintext. |
| `BA 47` / `BA 48` | Yes | — | `3` | Echoes command with `status = 0`. |
| `BA 49` | Yes | 4-byte arg + 1-byte `len` | `len + 4` | Returns `len + 4` bytes from the aliased report buffer. |
| `BA 4A` | Yes | 4-byte BE target addr | `3` | Arms deferred boot-target switch and reset. |
| `BA 4B` | No | ASCII payload (≤57 B) | `3` | Enqueues payload into `INPUT_QUEUE_COMMAND_DATA` (queue 1). |
| `BA 4C` | No | 4-byte BE offset + data | `3` | Writes `len - 4` bytes directly into live RAM `g_config` at `offset & 0xFFFF`. |
| `BA 4D` | No | 4-byte BE offset + 1-byte `len` | `len + 4` | Reads `len` bytes directly from live RAM `g_config` at `offset`. |
| `BA 4E` | No | `0x557043AA` (BE) | `3` | Clears `g_usb_session_active = 0` (`status = 1` on bad magic). |
| `BA 4F` | No | — | `3` | Sets `g_usb_session_active = 1`. |
| `BA 50` | No | — | `10` (`len=6`) | Returns 6-byte `g_base_radio_address`. |
| `BA 52` / `BA 68` | No | — | `0` | Silent (no IN report sent). |
| `BA 53` | No | — | `9` (`len=5`) | **Runtime Status**: `[0]`=flags (b0=`usb_session`, b1=`radio_connected`, b3=`1`, b5=`identity_validation_failed`, b6=`runtime_status_word[17]`, b7=req `len[7]`), `[1]`=`g_runtime_transport_state`, `[2]`=battery %, `[3]`=`g_runtime_status_word[7:0]`, `[4]`=`0x01`. |
| `BA 55` | No | — | `20` (`len=16`) | Returns 16-byte device identifier from `0x01000080`. |
| `BA 64` | No | — | `3` | Returns `status = 1`. |
| `BA 65` | No | — | `8` (`len=4`) | Returns constant capability token `00 00 00 08`. |

### 5.4 Native USB-COM / Serial Dispatcher (`dispatch_binary_command`)

Used on CH34x Bulk OUT `0x02` (32-byte packets, 9600 8N1) and Bluetooth SPP/GATT direct routes:
* `BA 04 <ascii...>`: Queues ASCII setup text (≤30 B per USB packet) into `INPUT_QUEUE_COMMAND_DATA`.
* `BA 05 <hex_bytes...>`: Expands binary bytes into uppercase hex after `%%SpecCode` and queues.
* `BA 06 <raw_bytes...>`: Forwards payload directly to internal `USART0` TX.
* `BA 07 <pattern>`: Queues stock buzzer feedback pattern.
* `BA 08 <01|02|03>`: Triggers vibration pulse (`4`, `6`, or `10` ticks; requires `CFG_VIBRATION_ENABLED`).
* `BA 09`: Reads live RAM `g_config` blocks.
* `BA 0A <0001|0002|0003>`: Returns version banner prefix (`0001`), battery % (`0002`), or low 16 bits of `inventory_count` (`0003`, BE).

---

## 6. Bluetooth & Wireless Transports

### 6.1 Bluetooth IPC & Callback Table

The ARM core exchanges messages with the Bluetooth controller over shared IPC RAM (`0x10004000`–`0x10004FFF`). `register_bluetooth_callbacks()` populates a 13-entry `LwtekBluetoothCallbackTable` at `0x10010524`:

| Event ID | Callback | Role |
| :--- | :--- | :--- |
| `0x02` | `bluetooth_link_event_callback` | Tracks `g_bt_link_state` (`INITIALIZE=0`, `RECONFIGURE=2`, `WAIT_CONNECTION=3`, `ACTIVE=4`), connection transitions, and pairing key save/restore. |
| `0x03` | `bluetooth_ack_event_callback` | Handles keyboard LED reports and stack ACKs. |
| `0x04` | `bluetooth_spp_rx_callback` | Receives BT Classic SPP payloads, dispatches binary commands, and replies via `bluetooth_send_spp_data()`. |
| `0x05` | `bluetooth_gatt_rx_callback` | Handles BLE GATT writes (`0x002A` / `2AA1`, `0x002D` / `FEC9`, `0x002F` / `2AA2`), Virtual BT control packets (`0xFB`/`0xFC`/`0xFE`), and OTA commands when `g_saved_transport_state & 0x40` is set; replies on handle `0x002A`. |
| `0x01`, `0x06`–`0x0C` | `bluetooth_common_event_callback` | Generic stack events. |

### 6.2 BLE Profiles, Virtual Bluetooth & RSSI Cutoff
* **Standard BLE (`s321`, Mode `3`)**: 438-byte GATT database (`0xEF93`) copied to `gatt_active_database` (`0x1000473B`), exposing Generic Access/Attribute, TX Power, Battery, Device Info, and Vendor Service `0xFEEA` (`2AA1`, `FEC9`, `2AA2`).
* **Alternate BLE HID (`AB Shutter3`, Mode `8`)**: 511-byte GATT database assembled at runtime by inserting the 91-byte HID report map (`0xF77B`) into `gatt_ab_shutter3_template` (`0xF149`), exposing HID Service `0x1812` (Keyboard Report ID `3`, Consumer Control Report ID `2`), Battery, and `0xFEEA`.
* **Virtual Bluetooth (Mode `9`)**: Framed packets (`0xFB`=status, `0xFC`=keyboard, `0xFE`=raw data) with ACK/retransmit tracking and pacing interval `8 * custom_pacing + 16` ticks.
* **RSSI / Quality Cutoff (`BA2E`)**: `poll_bt_rssi_bcd()` decodes `g_bt_ipc_rssi_bcd` (`0x10004E8B`) as `hi * 10 + lo` into a 4-sample ring. Keyboard reports are held if any sample exceeds `bt_report_cutoff` (default `86` when `0`); four samples `>= 96` trigger link recovery.

### 6.3 BLE OTA Firmware Update (`dispatch_firmware_update_command`)

Active when `g_saved_transport_state & 0x40` (`SAVED_TRANSPORT_UPDATE_SESSION`, entered via `%%SpecCodeBA1302AA55`). Operates on staging flash `0x40000`–`0x68000` with full-image CRC-16-CCITT verification on commit:

| Command | Arguments | Behavior |
| :--- | :--- | :--- |
| `BA 37` | 4-byte BE offset (`<= 0x28000`) | Erases 4 KB sector at `0x40000 + offset`. |
| `BA 38` | 4-byte BE offset + data | Writes `len - 4` bytes to `0x40000 + offset`. |
| `BA 39` | 4-byte BE offset + 1-byte `len` | Reads `len` bytes from `0x40000 + offset` (`len + 4` response). |
| `BA 45` | `0x55AAAA55` (BE) | Validates 48-byte header at `0x40000` (`length < 0x28000`, word `[24..27] == 8`, CRC-16-CCITT over `0x40008` matches `[4..7]`). On pass: sends `BA 45 09` via SPP, restores transport, saves config, and calls `install_staged_firmware(0x40024, 0x5000, length - 0x1C)`. On fail: restores transport with inventory erase and returns `status = 1`. |
| `BA 4B` | ASCII payload | Enqueues into `INPUT_QUEUE_COMMAND_DATA`. |
| `BA 54` | 1-byte feedback pattern ID | Sets `g_pending_feedback_pattern`. |
| `BA 65` | — | Returns constant `00 00 00 08`. |

### 6.4 Proprietary 2.4 GHz Dongle Radio

Bit-banged SPI transceiver using nRF24L01+ / XN297L commands (`0x07` STATUS, `0x25` RF_CH, `0x26` RF_SETUP, `0x2A`/`0x2B`/`0x30` addresses, `0x60`/`0x61` RX, `0xA0` TX, `0xE1`/`0xE2` flush):
* **Channels**: 4-entry pairing table (`0xADA2`) and 64-entry active hopping table (`0xADAB`).
* **Power Presets (`80`–`87`)**: `RF_SETUP` values from `0xADEB`: `80`=`0xE9`, `81`=`0xEA` (−1 dBm), `82`=`0xCB`, `83`=`0xD4` (+4 dBm), `84`=`0xEC` (+5 dBm), `85`=`0xD5` (+9 dBm), `86`=`0xE6` (default), `87`=`0xE7` (+11 dBm).
* **Packet Format**: Packs compact 2-byte keyboard records (`build_radio_keyboard_payload`) with sequence tracking, ACK/retransmit (`0x57`/`0x58`), and Num Lock / Caps Lock LED updates.

---

## 7. Internal UART & Optical Decoder (`Jooytec780`)

* **Routing**: `USART0` TX (9600 8N1) transmits commands to the `Jooytec780` decoder; `USART1` RX feeds decoded barcodes and SSI replies into `INPUT_QUEUE_SCAN_DATA`. GPIO 9 drives optical trigger activation.
* **SSI Tunneling**: `%%SpecCodeBA1E` and binary COM/SPP `BA 06` pass raw SSI frames (`0xC7` `PARAM_REQUEST`, `0xC6` `PARAM_SEND`, `0xE4` `START_DECODE`, `0xE6` `BEEP`) directly to the decoder. Replies return on the normal scan output stream followed by the controller's outer terminator (typically `0x0D`).
* **Group Separator (`0x1D`) Caveat**: `USART1` RX applies `gs_replacement` before queueing. Any binary SSI reply containing `0x1D` will be altered if `gs_replacement` is set to another value (e.g., `0xF9`) or dropped if `CFG_GS_CONVERSION_ENABLED` is clear. Set `CFG_GS_CONVERSION_ENABLED = 1` and `gs_replacement = 0x1D` (`%%SpecCodeBA3E02021D`) before issuing binary SSI queries.

---

## 8. Bootloader Summary (`LW-6.00B`)

* **Entry & Fallback**: Entered by writing `00 10 03` to flash `0x000000` (via `%%SpecCodeBA0EAA` or HID `BA 4A`) and resetting. While active, `GPIO_BOOT_STATUS_LED` blinks at 0.5 Hz. After **61 seconds** of inactivity, `bootloader_main` validates the application header (`AA 55` at `0x5003`), restores `00 50 03` to flash `0x000000`, and reboots into `LW-6.01P`.
* **USB Enumeration (`0115` vs. `0215`)**: At startup, `bootloader_main` reads 4 bytes from flash `0x4FFC` into `g_boot_metadata_word`. In HID mode (`g_usb_alt_descriptor_mode == 0`), `usb_phy_and_controller_init` sets USB PID to **`0581:0215`** if `g_boot_metadata_word == 0x00000108`, or **`0581:0115`** otherwise. An alternate CH34x-style serial descriptor (`1A86:7523`) is also present. Aside from the USB PID and metadata query responses, `0115` and `0215` behave identically.
* **Updater Transports & Commands**: Accepts CRC-32-checked `0xBA` frames over 64-byte USB HID (EP `0x03`/`0x83`) or hardware UART (`USART1` RX → `USART0` TX, 16-bit BE length). Flash transfers use a 256-byte XOR table generated by an 8-bit reflected LFSR (polynomial `0x7A`). Supported opcodes:

| Opcode | Name | Behavior |
| :--- | :--- | :--- |
| `0x32` / `0x66` | `GET_METADATA_LOW` | Returns `g_boot_metadata_word & 0xFFFF` (4-byte BE). |
| `0x37` | `FLASH_ERASE` | Erases 4 KB sector (`0x05000`–`0x7FFFF`; blocks `0x1000`–`0x4FFF`). |
| `0x38` | `FLASH_WRITE` | XOR-decodes and programs flash (`0x05000`–`0x7FFFF`; blocks `0x1000`–`0x4FFF`). |
| `0x39` | `FLASH_READ` | Reads flash (`addr < 0x1000` plaintext; `>= 0x1000` XOR-encoded). |
| `0x4A` | `SET_TARGET` | Arms deferred boot-target switch and reset. |
| `0x5D` | `SET_BAUD_RATE` | Schedules UART baud-rate change once TX/RX idle. |
| `0x64` | `QUERY_METADATA_STATE` | Returns status `0x12` if `g_boot_metadata_word == 0x108`, else `0x11`. |
| `0x65` | `GET_METADATA` | Returns full 32-bit `g_boot_metadata_word` (4-byte BE). |
| `0xFD` | `ACK_FD` | Sync / presence acknowledgment (`status = 0`). |