# LWTEK firmware findings

## Image identification

| Supplied file | Length | SHA-256 | Role |
| --- | ---: | --- | --- |
| `LW-6.00B_ARM_image.bin` | 13,748 bytes | `fff4bd6729d6b3f68228b18368d8e30c561a5098f8034e3fa104247695bef02f` | Bootloader |
| `LW-6.01P_ARM_image.bin` | 63,832 bytes | `25afadb0ef5931f2fabc06d224b7bf37d62d79e04773ca58acc10d82bc1ec29a` | Controller application |

Both files contain coherent little-endian ARM Thumb code. Each exactly matches a contiguous slice of the corresponding word-order-normalized capture, with zero byte differences. The boot image starts at capture offset `0x031F` and the application starts at `0x1BE6`. Subtract those offsets when comparing the earlier capture disassemblies with these files.

The boot image begins with the stack word `0x10014000` and reset vector `0x00000831`. `Boot:LW-6.00B` is at image offset `0x1000`, alongside USB HID and UART support elsewhere in the image. I found no literal SpecCode parser tokens or second settings dispatcher in this file.

The application begins with stack word `0x10014000` and reset vector `0x00000EA1`. `SW:LW-6.01P May 27 2024 10:36:49` is at `0x1000`, with `%%SpecCode` at `0x1908`. The scan parser recognizes setup tokens and the dispatcher maps 88 explicit base values including the extended BA route, plus 47 conditional layout indices. The layout-table copy further limits which selections can take effect. The BA dispatcher has 29 distinct handlers.

## Settings and transport

| Local application offset | Finding |
| --- | --- |
| `0x19E6`, `0x1A48` | Store a 244-byte configuration slot and compare saved versus running data. Saved-record signatures are `0x55AA1234` and `0xAA555678`. |
| `0x3A50` | Parses a byte from two uppercase hexadecimal digits. |
| `0x488E` | Custom pacing (`BA1B`) accepts values below `0x80` and then writes the byte at settings offset `+0x0C`. |
| `0x4982`, `0x49CE` | `BA3E` argument decoder and selector table. Affix counts are hexadecimal character counts, so a three-byte string uses a count of `06`. The device-name branch instead copies up to 16 raw text bytes. |
| `0x1524` | HID `BA 4B` sends the ASCII body from report offset 3 into the scanner's input queue, then returns status before command application. This is the general ingress used by the vendor's clock utility. |
| `0x1850`, `0x92B2` | In USB-COM, normal bulk OUT receive dispatches `BA 04` to the same input queue, removing the two-byte header. |
| `0x4B32`, `0x1898` | Scan-side `BA1E` and host-side `BA 06` UART forwarding calls. The board wiring and attached engine's configuration protocol remain unverified. |

The local capture `scanner_config_all.bin` contains one saved-defaults record and eight snapshots. The highest valid snapshot is slot 7 at `0x07EE00`. It matches the saved-defaults record and records sound index 2, a pacing value of 30, sleep value 178, CR termination, and GS replacement `F9`. The 768 recorded HID replies reconstruct the 12 KiB capture byte for byte. The app uses the same `BA 39` read format, CRC-32 request, and 16-byte blocks. It checks reply header, status, and length. Replies do not echo the requested address, so requests are kept sequential.

The prior scanner test returned responses to `BA0800` through `BA0803`. Much of the settings UI is based on firmware control flow and decoded manual evidence. The descriptions for bits controlled by `F8`–`FB` are kept at the storage level because their feature-level meaning remains unresolved.

## Scan mode, diagnostics, and wireless settings

**`12` enables no-loss mode.** The normal output queue spills a backlog into scanner flash, and the main loop reads it back automatically when queue space opens up. The flash append routine begins at application offset `0x09DE`, and the automatic refill starts at `0x0540`. The `16` manual inventory upload is unnecessary for replay. The manual scopes no-loss mode to the 2.4 GHz dongle and Virtual Bluetooth. The reconnect behavior has not been tested on hardware. [Scanner manual, p. 21](https://fccid.io/m/5c6e14002c6a54151082fba416ac0dfcf1080e7ae95ef2e22339391240439990.pdf#page=21)

**`39` prints the controller version report on the active scan-data route.** It queues the SW build banner and appends text read from flash. The optional forms add these diagnostics to the same report.

| SpecCode | Additional output |
| --- | --- |
| `3901` | `Burn:` and the date/time derived from a separate flash value. |
| `3902` | `Production time:` and up to 28 bytes of stored `Information:` text. |
| `39035A` | Fixed label `CPU:LW-3311`. |
| `3904AA` | `Internal flash: <value>KB` from a runtime capacity field. |

These are static findings for LW-6.01P. The suffix responses have not been confirmed on hardware.

| SpecCode | Control |
| --- | --- |
| `78` / `79` | Disable/enable the long-press Bluetooth HID search gesture. The manual describes an approximately eight-second hold. Firmware bit 6 gates the trigger-driven transport change. |
| `7A` / `7B` | Disable/enable the double-press on-screen keyboard gesture. Firmware bit 3 gates the same mode-dependent signaling routine used by `1A`. |
| `7C` / `7D` | Select lower/higher buzzer pitch. The manuals label them 2 and 2.7 kHz. Firmware bit 4 chooses PWM counts of 12,000 or 9,600 for `7C`, and 8,888 or 8,000 for `7D`, depending on the sound event. Sound level is a separate setting. |

**`80`–`87` set the 2.4 GHz radio preset.** All eight writes fit the Panchip XN297L register layout with 250 kbps selected and different power codes. The dBm values below are datasheet examples. The exact chip and measured power remain unverified. The saved dump used `86`. [Panchip XN297L register map](https://www.panchip.com/static/upload/file/20220915/1663227068200329.pdf#page=34)

| SpecCode | RF_SETUP | Documented example |
| --- | --- | --- |
| `80` | `E9` | Unknown |
| `81` | `EA` | −1 dBm |
| `82` | `CB` | Unknown |
| `83` | `D4` | +4 dBm |
| `84` | `EC` | +5 dBm |
| `85` | `D5` | +9 dBm |
| `86` | `E6` | Unknown |
| `87` | `E7` | +11 dBm |

**`BA1B` sets pacing.** The argument is one hex byte, `00`–`7F` (decimal 0–127). The manual labels `05`, `0A`, `14`, `1E`, `28`, and `32` as 5, 10, 20, 30, 40, and 50 ms. `BA1A01` enables the custom delay and `BA1A00` disables it without clearing the stored value. The scanner passes that byte to the 2.4 GHz dongle when enabled. A Virtual Bluetooth keyboard path instead computes `8 × value + 16` in internal timer counts. The wall-clock timing on each transport remains unmeasured. `B0`–`B3` write decimal 0, 10, 30, and 100 to the same setting. The capture stored 30 with the gate disabled. [Scanner manual, p. 31](https://fccid.io/m/5c6e14002c6a54151082fba416ac0dfcf1080e7ae95ef2e22339391240439990.pdf#page=31)

## Additional BA controls

All commands here are textual SpecCodes. The controls are based on the LW-6.01P firmware trace. The physical wiring of GPIO 9, on-cable pairing and charging behavior, and the Bluetooth cutoff units remain unverified.

| SpecCode | What the firmware does |
| --- | --- |
| `BA0D` | Takes a HID modifier byte and keyboard usage. The wired HID path and the applicable connected Bluetooth path queue a press and an empty release report. Dongle mode packs the pair into its wireless keyboard stream subject to link-state checks. |
| `BA1C00` / `BA1C01` | Select normal or timed trigger handling for GPIO 9. In the timed branch the latched trigger state and the `BA25` countdown affect when the pin is driven low. The board connection could be a lighting or scan-engine control. |
| `BA1F00` / `BA1F01` | Use normal USB-session detection or clear the session flag in the main loop. The pairing command `99` checks that flag before it can start, which makes pairing while cabled plausible. The hardware itself continues to have USB power available while the host supplies VBUS. The charge controller's behavior is untested. |
| `BA2500xx` | Store a trigger countdown value of 0–255. The trigger loop loads the integer part of `50 × value / 8` into the countdown. |
| `BA26` | Clears or sets saved flag 23. No feature-specific reader has been identified. |
| `BA2E` | Set a Bluetooth keyboard-report cutoff. A stored zero uses decimal 86. The selected saved record in the supplied capture has `55` hex (85 decimal) at `+0x70`. One path can withhold a keyboard report when any of its last four samples exceeds the cutoff. A separate condition can reinitialize the link if all four samples reach 96 or more. |
| `BA2F` | Enable or disable Linux-style Unicode entry. The keyboard path sends Ctrl+Shift+U, four hex digits and Enter. |
| `BA3000` / `BA3001` | Keep or suppress feedback event `0B` and its wait before the firmware's sleep transition. This is a persistent setting affecting eligible transitions while enabled. |
| `BA31` | Enable Group Separator conversion to literal `<GS>` in the scanner's UART input path. |
| `BA3B` | Enable or disable the flag that selects alternate BLE HID mode 8 on applicable transport transitions. Its GATT table contains HID service `0x1812` and keyboard and consumer reports. |
| `BA42` | Enable or disable Escape-prefixed keyboard entry. Enabling it clears the `BA2F` flag. The intended host input method remains unidentified. |
| `BA50` | Include or omit the mode suffix in the Bluetooth name. The traced name builders use `HID`, `spp`, `BLE`, and `HG` in different modes. |

### Custom slots, Cyrillic mapping, and service paths

- **F13–F24** occupy keyboard usage IDs `68`–`73`. `BA11` and `BA3E06` accept them in each of the four slots. The wired keyboard descriptor at `0xF6F6` declares a keyboard usage maximum of `90` hex. The formatter copies the stored usage into the report. Host behavior on a physical scanner has not been measured. [USB HID usage tables](https://www.usb.org/sites/default/files/hut1_12.pdf#page=56)
- **BA11** arms a slot and consumes two subsequent `%%xx` barcodes. The first supplies a modifier mask from `00` through `07`, and the second supplies a HID usage. The firmware writes the pair into settings `+0x74` through `+0x7B`, marks settings dirty, and reloads the active map. Map 0 copies those four pairs to output bytes `04` through `07`. `BA3E06` also writes the same pair via a single command. The [prefix example](README.md#use-a-custom-key-as-a-prefix) gives the ordered barcodes.
- **BA14** selects Cyrillic byte order for the Russian keyboard layout (index `0C`, SpecCode `4C`). `BA1400` uses the CP1251 order and `BA1401` loads the KOI8-R override. The key usages and case bits match all 64 Cyrillic alphabet positions in the `C0`–`FF` range. This evidence covers keyboard output for those single-byte characters.
- **BA13** enters or restores temporary service transports. One entry branch backs up the prior mode and framing options, selects internal mode 2 and erases inventory storage. Another selects mode 3. The restore path reapplies the backup and can also erase inventory. The scanner's service exchange and resulting host enumeration remain unverified.
- **BA0E** schedules the updater's deferred boot-target change. The worker checks the target in flash and can replace the three-byte boot-selection record before requesting reset. The selected entry matches the scope of the LW-6.00B bootloader capture. The scanner's saved low-flash record targets the application during ordinary operation. Post-reset USB enumeration and the complete live transition remain unverified.

### Transport and radio details

| SpecCode | Firmware behavior |
| --- | --- |
| `AB` / `AD` | Both select internal mode 2, the Bluetooth SPP path. AD sets saved bit 7 and AB clears it. The manual calls AD Android input. Its Android app or input method and the downstream use of the bit remain unresolved. |
| `A9` / `AF` | Both select Virtual Bluetooth mode 9. A9 clears the USB virtual-serial option. AF sets it and reinitializes USB unless both settings are already active. Simultaneous delivery is untested. |
| `BA06` | External 2.4 GHz test submode, channel-sweep gate, or direct channel write. The sweep wraps from decimal channel 70 to 10. Native USB-COM BA 06 instead forwards bytes to the internal UART. |
| `BA44` | Temporarily advertises four supplied bytes twice in a BLE advertising buffer. This fits a device-discovery or matching tag. The receiving side and any pairing handshake are unverified. |
| `BA52` | Selectors 00–02 reset one of two radio records. Selectors 03–04 zero one of two six-byte Bluetooth peer addresses. |

## Direct configuration over the USB cable

**HID.** VID/PID `0581:0115` has the HID configuration collection on interface 1, with report ID `BA` and interrupt OUT endpoint `03`. The receive callback buffers the report, and the task calls the HID dispatcher. In the switch at `0x13A8`, opcode `4B` reaches `0x1524`, queues the number of bytes specified at report offset 2, sets the input-ready flag, and returns `BA 4B 00` before the parser applies the command. The input task passes the queued payload to the same percent-command recognizer reached by scan input. The 57-byte application limit keeps the dispatcher's initial reads, including four look-ahead bytes, within the 64-byte report. The `88` clock payload is one use of the general command path.

**USB-COM.** The alternate device descriptor at `0xF61F` advertises `1A86:7523`, and the configuration descriptor at `0xF683` has a vendor-specific interface and 32-byte bulk OUT endpoint `02`. The firmware handles CH34x-style USB control requests itself. The normal bulk receive path calls the binary dispatcher at `0x1824`; its `BA 04` branch sends the remaining bytes to the same queue and sets the same input-ready flag. The application uses one write at 9600 8N1 and limits the ASCII payload to 30 bytes to fit the command plus header into one bulk packet. Another branch can enqueue unwrapped bytes when the CH34x divisor register write selects a special value. The GUI uses the explicit `BA 04` command.

The USB identity and register names can be cross-checked against the [Linux CH341 driver](https://github.com/torvalds/linux/blob/master/drivers/usb/serial/ch341.c).

The direct transports exercise controller commands. The separate Jooytec optical engine's configuration dialect and its behavior over the internal UART remain unresolved. Mode changes can switch the active USB descriptor mid-profile.

## Native diagnostics and runtime flags

Offsets in this section are relative to the supplied LW-6.01P ARM image.

| Native command | Image offset | Traced behavior |
| --- | --- | --- |
| HID `BA 4D`, COM `BA 09` | `0x15EA`, `0x192C` | Copy from running settings RAM. The GUI requests only fixed blocks for settings, inventory counters and signatures. |
| HID `BA 50` | `0x1594` | Returns the six bytes at `0x1001051C`, the base radio identifier field. |
| HID `BA 53` | `0x1590`, `0x1608` | Returns five data bytes containing status flags, a runtime transport value, a battery level value, another runtime byte, and a report marker. |
| COM `BA 05` | `0x185C` | Prepares `%%SpecCode` plus uppercase hexadecimal expansion of the supplied bytes. With the 32-byte endpoint and two-byte header, one transfer fits 30 binary bytes, including the opcode and count fields. |
| COM `BA 06`, `BA 07` | `0x1894`, `0x189E` | Forward to the selected UART or queue a stock buzzer event. The utility uses stock event 2, which the firmware also queues when inventory upload finishes. |
| COM `BA 0A` | `0x195A` | Selector 1 emits the version banner up to the first space, selector 2 the battery level value, and selector 3 the low 16 bits of the inventory count, big-endian. |

The full inventory count is the 32-bit word at settings offset `+0x8C`. The scan path increments it at image offset `0x2762`, the inventory count command formats that same word, and the inventory clear routine zeros it. The supplied saved snapshots all contain zero in this field.

For **HID BA 53**, bit numbering starts at the low bit of the first data byte:

| Bit | Evidence |
| --- | --- |
| 0 | Copies the main USB-session flag. USB setup handlers set it, and startup clears it. The main loop reacts to changes by reconfiguring output routes. |
| 1 | Copies the radio link state. Radio event paths set it and clear it on disconnect and timeout paths. The setup parser also consults this state when choosing a transport. |
| 2, 3, 4 | This response builder forces 0, 1 and 0 respectively. |
| 5 | Copies the startup identity-validation result. The validation routine returns 0 on a match and 1 on its fallback path. |
| 6 | Copies bit 17 of the state word at `0x1001055C`. The same reply copies that word's low byte separately. The startup initializer sets the word to zero. I found no feature-specific writer to explain these fields. |
| 7 | Preserved from the request length byte. The utility requests status with a length of zero. |

The battery value comes from the same helper as the COM battery query. It is displayed as the firmware's level value. The GUI treats the flags as status and also displays the five raw response bytes.

## Supplied capture comparison

The full dump and 16-byte probe both agree with their logs and report files. The probe bytes match the first 16 bytes of the full dump. The nine valid records contain eight snapshots and one saved-default record. The startup-selected snapshot is slot 7 at `0x07EE00`. Its full record matches the saved defaults. Across the snapshots, changes outside the second pairing record occur only at `+0x05` (bit 10 in one slot), `+0x08` (transport values 0, 1 and 2), and `+0x0F` (GS selector `1D` versus `F9`). The last snapshot stores `F9` with GS conversion enabled and the high-byte conversion flag clear. The traced UART1 handler puts byte `F9` into the controller input queue on that path. Final host representation depends on the output transport.

The four-byte fields displayed by `BA0800` and `BA0801` are stable across all nine records. The log's USB descriptor serial, `00000000011C`, is a literal in both supplied images at bootloader offset `0x1B94` and application offset `0x8934`. It should not be treated as a unique physical scanner ID. The settings dumps do not contain the ADC calibration data or the live authorization result.

## Verification

I matched both supplied binaries to the normalized captures, disassembled the relevant application branches, and decoded generated barcodes with ZXing-C++. I replayed the 768 recorded HID replies, parsed the real saved settings capture, and exercised the GUI, profile serialization, both barcode preview formats, and print export. The direct HID and COM command paths were exercised with simulated devices. No matching USB scanner configuration interface or COM port was available for a physical send.

The bundled `evidence.json` preserves the earlier dispatcher and field maps and the manual catalog's source URLs. The embedded map retains capture offsets alongside translated application offsets.
