# Technical notes — Vivo V20 SE (V2022) unlock + root

*By u/CoffeeMilkyGalaxy on Reddit ([Milky-way-Galaxy](https://github.com/Milky-way-Galaxy) on GitHub), December 2026.*

Reference analysis and receipts for the procedure in [GUIDE.md](GUIDE.md). Everything below was performed on the author's own phone. No Vivo firmware, EDL loader, or Magisk APK is redistributed in this repo.

## 0. Tested device and final state

| Item | Value |
|---|---|
| Phone | Vivo V20 SE (`V2022`, product `2023TN`, device `2023`), global |
| SoC | Qualcomm SM6125 / Snapdragon 665 (`trinket` / `nicobar`) |
| OS | Funtouch OS 12 / Android 12 |
| Build | `PD2038CF_EX_A_8.9.50` (fastboot/kernel cmdline shows `PD2038F_EX_A_8.9.50`) |
| Storage | UFS, 6 LUNs, 4096-byte sectors |
| Bootloader state | `unlocked: yes`, `oem device-info` → `Device unlocked: true`, `critical unlocked: true` |
| Verified boot | `ro.boot.verifiedbootstate=orange`, `ro.boot.flash.locked=0` |
| Root | `su -c id` → `uid=0(root) gid=0(root) groups=0(root) context=u:r:magisk:s0` |
| Magisk | v24.3 (`24300`), `magisk -v` → `24.3:MAGISK`; app: Installed `24.3 (24300)`, Ramdisk Yes, Zygisk No |
| Persistence | Unlock and root both survive reboot; build still `PD2038CF_EX_A_8.9.50` |
| ABL in flash | Vivo-signed `PD2038F_EX_A_6.72.7` ABL (not the stock 8.9.50 ABL) |

Proof photo of Root Checker Basic on the V2022 (taken 2026-12-24 09:52, after the final boot): [img/root-checker-v2022.jpg](img/root-checker-v2022.jpg). It reports “Congratulations! Root access is properly installed on this device! Device: V2022, Android Version: 12” while its statistics card still says “Root Access Available: No” for the V2022 model (that card is generic model metadata, not the device check).

## 1. Chain overview

```text
Stock 8.9.50 (locked)
  │
  │  EDL 9008 (pins 3 & 4) + Vivo Nicobar Firehose loader
  │  Firehose `patch` command (8-byte writes, no auth gate)
  ▼
6.72.7 ABL written to LUN4 sectors 76294..76360 (verified 67/67 sectors)
  │
  │  XBL accepts the older Vivo-signed ABL (RSA chain still valid)
  ▼
Boot fastboot on 6.72.7 ABL
  │
  │  Raw USB: getvar … → download:400 + 1024 zero bytes → flash:vendor → vivo_bsp unlock_vivo
  │  6.72.7 unlock handler checks `tbnz w0,#0x1f`; auth failure returns positive 0x70
  ▼
Unlock success path sets flags at 0x76ed0, persists 0x998-byte VB structure (0x1db70)
  │
  │  fastboot reboot bootloader → getvar unlocked: yes
  │  Vivo abnormal-state screen → CLEAR ALL DATA (userdata wiped, unlock stays)
  ▼
Android 12 / 8.9.50, bootloader unlocked
  │
  │  Magisk v24.3 app: Select and Patch a File on stock 8.9.50 boot.img
  │  + three kernel byte patches (mount + su filename checks)
  ▼
Flash vivo_root_boot.img → Magisk 24.3 + su, survives reboot
```

## 2. EDL stage — writing the 6.72.7 ABL

### 2.1 Entry and loader

- EDL is Qualcomm HS-USB QDLoader 9008 (`USB\VID_05C6&PID_9008`). On the tested phone it was entered only by shorting charging-port pins **3 & 4** while plugging USB into the PC. `adb reboot edl` / `fastboot oem reboot-edl` did not work (the FB command requires Vivo's RSA-signed challenge; the private key is not available).
- Sahara HWID: `0x0010a0e100730003` (MSM_ID `0x0010a0e1`, OEM `0x0073`, MODEL `0x0003`), serial `0x852d30fc`.
- Loader: `vivo_nicobar/V20_SE_PD2038CF.elf`, 614,492 bytes, SHA-256 `DF5A722F49DFDE815A2B24204F016BF5DFF2E7834E10FE6D177D0934141C60F2`. Build string inside: `Sep 13 2020`, `vivo_nicobar/V20_SE_PD2038CF.elf`, ELF entry `0xc22e728`.

### 2.2 Why the loader's `patch` command works

The Vivo Nicobar Firehose loader has an 18-entry command handler table. Relevant handlers (offsets from the loader-base analysis in the December 2026 session):

| Command | Handler | Access |
|---|---|---|
| `program` | `0xc235be0` | blocked unless `allow_rw` at `0xc103144` is 1 |
| `read` | `0xc235e64` | blocked unless `allow_rw` is 1 |
| `patch` | `0xc2360d8` | **no `allow_rw` / auth gate** |
| `erase` | `0xc236924` | requires `allow_rw` |
| `getsha256digest` | `0xc235360` | read-only, no gate |
| `query_auth_id_info` / `parse_sig` | `0xc237f34` / `0xc2382a4` | Vivo authentication flow |

`allow_rw` at `0xc103144` is set only by the loader's authenticated flow; without Vivo's signature it stays 0, so `program`/`read`/`erase` return “operation is not allowed for write/read”. The deprecated `patch` handler still executes:

- Parses `filename="DISK"`, `physical_partition_number`, `start_sector`, `byte_offset`, `size_in_bytes` (max 8), `value`.
- Reads the 4096-byte sector, modifies at most 8 bytes at `byte_offset`, writes the sector back.
- Prints `patch command is deprecated` but acknowledges with `ACK`.

That gives an arbitrary 8-bytes-at-a-time write inside a sector. `getsha256digest` provides read-only digests of any sector/LUN for preflight and verification.

### 2.3 Partition mapping

From the official 8.9.50 `rawprogram4.xml`:

| Partition | LUN | Start sector | Sectors | Notes |
|---|---:|---:|---:|---|
| `abl` | 4 | 76294 | 16384 allocated | `abl.elf` = 274,432 B = **67 sectors** on disk at 76294..76360 |
| `devinfo` | 4 | 133062 | 1 | previously written to the “unlocked model” state, but the lock state is enforced from RPMB/TEE on this secure-boot device; did not unlock |
| `boot` | 4 | 100998 | 24576 | 8.9.50 `boot.img` is 100,663,296 B |

Never touched LUN 0/GPT with this tool. (A prior December 3 session had ACKed a one-byte `patch` of LUN 0 sector 0 byte 0; the phone still booted, so it was noted but not relied on.)

### 2.4 Write run and resume

- Preflight (`--mode sha`) compares the SHA-256 of local sectors 0, 1 and 66 with flash digests at LUN4 sectors 76294, 76295, 76360. On the tested phone all three matched the stock 8.9.50 `abl.elf` (`ffe7b3ce…1128c2f3`), confirming the mapping before any write.
- Write of the 6.72.7 `abl.elf` (`dfd29d52…9d454fb7`) is 67 sectors × 512 eight-byte patch ops = **34,304 patch requests**.
- Observed rate: ~1,460–1,500 operations/s (~23 s for the whole 67 sectors).
- **Interruption on the real run:** a USB pipe error stopped the first write at sector index **48** (`next_sector_index: 48` in the progress JSON). The phone was powered off, re-entered EDL via pins 3 & 4, and the write resumed with `--start-index 48`: 19 sectors / 9,728 ops in 6.6 s.
- Verification then hashed all 67 sectors from flash and compared them with the local 6.72.7 file: **67/67 match**.
- On reset, XBL accepted the older Vivo-signed ABL (RSA chain still valid) and Android booted normally, still locked.

Dead ends around the ABL downgrade:

- A 2020 `rom_meta/abl.elf` (4,206,592 B, SHA-256 `2b1cebc811ee7d79626fe278d5d336a0064fba4056f32dba56efc5b0bfda8e3a`) is also accepted by XBL, but while locked it has no `flash:`/`erase:`/unlock commands (normal boot looped at the Vivo logo). It was later used for a test and then overwritten.
- A signature-flipped 8.9.50 ABL was rejected by XBL and the phone dropped to EDL 9008 (dead end; do not try modified signed ABLs).
- 8.79.22 ABL (SHA-256 `e6b270c9e495bcc6bd32473c2d760cdc0b0877c828c438a51ce17f37f78cfbfd`) already carries the patched unlock check (see next section); not usable.

## 3. Unlock stage — the 6.72.7 `unlock_vivo` bug

### 3.1 The command sequence

The raw-USB sequence follows [h4ckm310n/Unlock-Vivo](https://github.com/h4ckm310n/Unlock-Vivo), but on the 6.72.7 ABL no parallel fastboot session was needed. Exact recorded device transcript (2026-12-22, fastboot USB `18d1:d00d`):

```text
OUT b'getvar:has-slot:vendor'      (len=22)
  IN b'FAILGetVar Variable Not found'
OUT b'getvar:max-download-size'    (len=24)
  IN b'OKAY805306368'
OUT b'getvar:is-logical:vendor'    (len=24)
  IN b'FAILGetVar Variable Not found'
OUT b'download:400'               (len=12)
  IN b'DATA400\x00\x00\x00\x00\x00\x00'
  DATA sent 1024 bytes
  IN b'OKAY'
OUT b'flash:vendor'               (len=12)
  IN b'FAILunknown command'
OUT b'vivo_bsp unlock_vivo'       (len=20)
  IN b'OKAY rebooting bootloader'
```

After this, `fastboot oem device-info` immediately reported `Device unlocked: true` / `Device critical unlocked: true`. `fastboot getvar unlocked` still said `no` because that variable is built from the flag at bootloader start; after `fastboot reboot bootloader` it read `unlocked: yes`.

### 3.2 Root cause in the 6.72.7 ABL

Relevant 6.72.7 disassembly (offsets are ABL ELF virtual addresses; functions verified against the 6.72.7 decompressed ABL blob):

```text
; command handler for "vivo_bsp unlock_vivo" (command table points here)
03d330: stp      x30, x19, [sp, #-0x10]!
...
03d348: add      x2, x2, #0xab4      ; 0x5dab4 'hedgehog' (unlock key name)
03d34c: bl       #0x3d288            ; auth wrapper → 0xf5d4/0xf99c
03d350: tbnz     w0, #0x1f, #0x3d388 ; only negative return treated as failure
03d354: bl       #0x28c18            ; read current unlock flag (0x76ed0+0xd)
03d358: tst      w0, #0xff
03d35c: b.ne     #0x3d378
03d360: mov      w0, wzr
03d364: mov      w1, #1
03d368: bl       #0x28d78            ; set flag, persist VB structure
03d36c: mov      w0, #1
03d370: mov      w1, #1
03d374: bl       #0x28d78
03d378: ... ' rebooting bootloader'
```

The authentication function returns:

- `0` on a valid RSA signature;
- positive error codes (`0x6f`, `0x70`, `0x71`, `0x72`, `0x73`, `0x74`) on failure;
- the wrapper at `0x3d288` returns `-1` only for invalid argument sizes (`w1 <= 0x200`) or bad key names.

The auth function accepts response lengths only in `0x201..0x2ff` (the last 512 hex chars decode to the 256-byte RSA signature; the prefix is the signed challenge containing `&key=hedgehog&op=unlock…`). For any other length it returns **`0x70`** (e.g. `0xfa68` subtracts `0x201`, `0xfa6c` compares against `0xfe`, else `0x70`).

`download:400` + 1024 bytes leaves the fastboot transfer length `[G+0x28] = 0x400`, which the dispatcher passes to the handler as `w2`. The wrapper accepts `0x400` as an argument size (it only sends sizes `<= 0x200` to the “size error” path), so the auth function runs with length `0x400`, hits the range check, and returns **`0x70`**.

In 6.72.7, `tbnz w0, #0x1f` branches to failure only when bit 31 is set. `0x70` is positive, so the handler falls straight through to the unlock-success path:

1. `0x28c18` checks the unlock flag byte at `0x76ed0 + 0xd`.
2. If unset, `0x28d78(0, 1)` and `0x28d78(1, 1)` set the flag bytes at `0x76ed0` (`+0xd`, `+0xe`; the 0x998-byte structure also carries state at `+0x90`) and persist it by calling `0x1db70(w0=1, x1=0x76ed0, w2=0x998)`, the VB protocol writer that stores the 0x998-byte structure.
3. It prints `rebooting bootloader` and jumps to the reboot path.

Patched builds (8.79.22 and 8.9.50) change the check to `cbz w0` — only a zero return (= valid signature) succeeds. That is why the downgrade to 6.72.7 is required.

`getvar unlocked` is built during bootloader variable-table construction using `0x28c18`, so before a reboot it still reports the old value; `oem device-info` reads live flags. The flag persistence is real and survives warm bootloader reboots and full power cycles.

### 3.3 After unlock: the “machine is abnormal” screen

Unlocking with existing encrypted userdata makes Vivo's recovery/abnormal-state screen appear:

> `Note: The machine is abnormal and will be restored to factory settings. All user data is cleared when the recovery is complete.`
> Options: `CLEAR ALL DATA` (also shown as `Clear all data`) / `SHUT DOWN` (`Shut down`).

- `CLEAR ALL DATA` wipes userdata and boots fresh Android 12 / Funtouch OS 12, still build `PD2038CF_EX_A_8.9.50`, bootloader unlocked, 6.72.7 ABL still in flash.
- `SHUT DOWN` does not revert the unlock; the same screen returns next boot.

## 4. Root stage — Magisk v24.3 + three kernel patches

### 4.1 Why Magisk versions mattered

- **Magisk v31.1 (first try):** manually patched boot booted `magiskinit` (mounted `/debug_ramdisk`), but `magiskd` never ran, `/debug_ramdisk/su` returned `Operation not permitted`, and the app showed “Not Installed”. The session traced this to a Vivo init.rc-injection restriction that blocks newer Magisk's daemon start (referenced in the session as Magisk issue #6081) and switched to **v24.3**, which is reported working on Vivo Android 12.
- **Magisk v24.3, manual `boot_patch.sh` only:** `magiskd` now started as root (`u:r:magisk:s0`), so the init.rc restriction was bypassed — but the Magisk app still showed “Installed N/A” and `su` was missing. Reason: `magisk_env()` sources binaries from `/data/user_de/0/com.topjohnwu.magisk/install` (the Magisk app creates it during its own “Select and Patch a File” flow); without that directory it cannot populate `/data/adb/magisk`.
- Running the official app's **Install → Select and Patch a File** once on the stock 8.9.50 `boot.img` created that install directory. The app-generated patched image had SHA-256 `0069757921d47e28ebed377bbd1b3fe9e89dc5078e167b5fe58853096bb654f7`, identical to the manually patched image, so the app flow was consistent with the tested one.
- **Vivo kernel restrictions (Magisk issue #5148):** even with `magiskd` alive and `/data/adb/magisk` populated, Vivo's kernel blocked Magisk's `/system` bind mounts (`EPERM`) and blocked execution of files named `su`. Three byte patches in the kernel fixed it.

### 4.2 The three kernel patches

All three are applied to the **unpacked kernel** (the `kernel` file produced by `magiskboot unpack boot.img`, 37,421,568 bytes on the tested image). Each source pattern occurs exactly once in the tested 8.9.50 kernel.

| # | What | Original hex | Patched hex | Kernel offset | Effect |
|---|---|---|---|---|---|
| 1 | Vivo `do_mount_check` `/system` obfuscated string (XOR `bdbcbbbab9b8b7` applied to `/system`) | `0092CFC2C9CDDDDA00` | `0092CFC2C9CEC0DB00` | `0x175C068` | Changes `/system` to `/syswxl` in the mount allowlist check, letting Magisk bind-mount `/system/bin` |
| 2 | Vivo `su` filename exec check #1 (`cmp w9, #0x73` 's' → `#0x77` 'w') | `3FCD0171C100005409054039` | `3FDD0171C100005409054039` | `0x403DEC` | Kernel checks for filename “wu” instead of “su”, so executing `/system/bin/su` is no longer blocked |
| 3 | Vivo `su` filename exec check #2 (same `cmp 's'` → `cmp 'w'`) | `3FCD01712101005408054039` | `3FDD01712101005408054039` | `0x403E88` | Second exec check patched |

Observed effect of missing patches during development:

- Without patch 1: Magisk log showed `mount tmpfs->/system/bin failed with 1: Operation not permitted`; magic-mount binds all failed.
- Without patches 2/3: `/system/bin/su` existed, but executing it returned `Operation not permitted` (`EPERM`); `/system/bin/magisk` worked. Using only one of patches 2/3 was not enough.
- With all three: stock Magisk v24.3 + stock `/system/bin/su` work normally; no `su`→`suu` rename is needed.

### 4.3 Boot image hashes

| Image | Size (bytes) | SHA-256 |
|---|---:|---|
| Stock 8.9.50 `boot.img` | 100,663,296 | `F0034D40F5AB985A42B6E791946E101238577F9235D9886616ECCB37C455231B` |
| App-patched 8.9.50 boot with Magisk v24.3 (`magisk_patched-24300_*.img`) | 100,663,296 | `0069757921D47E28EBED377BBD1B3FE9E89DC5078E167B5FE58853096BB654F7` |
| Final rooted boot (`magisk24_vivo_root_boot.img`, app-patched + 3 kernel patches, repacked) | 100,663,296 | `E29C9B7A5EEEB9919435EA67D632C292F6346D38205EEA36E88DCC9A847CB62B` |

`scripts/vivo_boot_patch.py` reconstructs the final image from the app-patched input via adb + `magiskboot` and checks the output hash against the reference when the input hash matches `006975…`.

## 5. File hashes used

None of these files are in this repository. Verify files from your own firmware/APK sources against these hashes.

| File | Size (bytes) | SHA-256 |
|---|---:|---|
| 8.9.50 `abl.elf` (stock ABL, backup) | 274,432 | `FFE7B3CEBD66FBFA2B721B0B0EEB90B67F8DF6F13B0E38C020AD6DA21128C2F3` |
| 6.72.7 `abl.elf` (vulnerable, flashed) | 274,432 | `DFD29D527C4D24F50CF46B697683B59AD400EFC5242A4A678336F38D9D454FB7` |
| 8.79.22 `abl.elf` (patched, not used) | 274,432 | `E6B270C9E495BCC6BD32473C2D760CDC0B0877C828C438A51CE17F37F78CFBFD` |
| 2020 `rom_meta/abl.elf` (dead end) | 4,206,592 | `2B1CEBC811EE7D79626FE278D5D336A0064FBA4056F32DBA56EFC5B0BFDA8E3A` |
| Vivo Nicobar loader `V20_SE_PD2038CF.elf` | 614,492 | `DF5A722F49DFDE815A2B24204F016BF5DFF2E7834E10FE6D177D0934141C60F2` |
| 8.9.50 `boot.img` | 100,663,296 | `F0034D40F5AB985A42B6E791946E101238577F9235D9886616ECCB37C455231B` |
| 8.9.50 `vbmeta.img` | 8,192 | `C54B4DE1358BBFEF231417297250B95E4C40E4C047086F10D62EE6AF0D848B9C` |
| Official `Magisk-v24.3.apk` | 10,878,069 | `8E37F8119B03A2D3289CB8DD5B484CA67DD9E76C84B29FC9D6FE5F741A1B8916` |
| `lib/arm64-v8a/libmagiskboot.so` inside v24.3 APK | 616,696 | (extracted from the above APK; used as `magiskboot`) |

The 6.72.7 `abl.elf` came from the `PD2038F_EX_A_6.72.7_vivo_qcom_LA.UM.9.11.r1-01500-NICOBAR-sm6125_split` firmware package. The stock 8.9.50 files came from the official 8.9.50 firmware ZIP (`PD2038CF` / `PD2038F` build), which was extracted locally.

## 6. Verification receipts

### 6.1 Unlock receipts (2026-12-22)

- EDL write: resumed at sector 48; `VERIFY OK: 67/67 sectors match`; SHA-256 of local file `dfd29d52…9d454fb7`.
- Raw fastboot transcript: shown in section 3.1 (`vivo_bsp unlock_vivo` → `OKAY rebooting bootloader`).
- Immediately after trigger: `oem device-info` → `Device unlocked: true`, `Device critical unlocked: true`.
- After `fastboot reboot bootloader`: `fastboot getvar unlocked` → `unlocked: yes`; `oem device-info` → `Device unlocked: true`, `Device critical unlocked: true`.
- Later checks on 2026-12-23 and 2026-12-24 while rooted: `fastboot getvar unlocked` → `unlocked: yes` (re-confirmed at 08:21 and again during final cleanup).

### 6.2 Root receipts (2026-12-24)

- First verified root shell after approving the Magisk superuser prompt:

```text
$ adb shell su -c id
uid=0(root) gid=0(root) groups=0(root) context=u:r:magisk:s0
```

- After `adb reboot` (so a real cold boot on the flashed root image):

```text
uptime: up 0 min
su -c id: uid=0(root) gid=0(root) groups=0(root) context=u:r:magisk:s0
magisk -v: 24.3:MAGISK
ro.boot.verifiedbootstate: orange
```

- Magisk state (final checks):
  - `magisk -v` → `24.3:MAGISK`; `magisk -V` → `24300`
  - package `com.topjohnwu.magisk` versionName `24.3`
  - App Home: Magisk Installed `24.3 (24300)`, Ramdisk `Yes`, Zygisk `No`
  - Superuser: `Shell` (`com.android.shell`) toggle ON, root granted
  - `/system/bin/magisk` exists (222,928 B, root:root); `/system/bin/su` → `./magisk`
  - `/data/adb` contains `magisk`, `magisk.db`, `modules`, `post-fs-data.d`, `service.d`
  - `/data/adb/magisk` is populated: `addon.d.sh`, `boot_patch.sh`, `busybox`, `chromeos`, `magisk32`, `magisk64`, `magiskboot`, `magiskinit`, `util_functions.sh`
  - `su -c id` capabilities: `CapEff=0000003fffffffff`, `CapBnd=0000003fffffffff`
- Boot state while rooted: `ro.boot.verifiedbootstate=orange`, `ro.boot.flash.locked=0`; fingerprint/build unchanged `PD2038CF_EX_A_8.9.50`.
- `fastboot getvar unlocked` while rooted → `unlocked: yes` (root and unlock coexist).
- Final cleanup: `/data/local/tmp` test artifacts removed (debug rc scripts, temp boot images, logs, diagnostics); phone left on home screen. Test/backup images remain in `/sdcard/Download` on the phone (`boot.img`, `magisk_patched-24300_lnQMw.img`, `magisk_patched-24300_dJfXY.img`).

Note: reading raw block devices via `su` (e.g. `dd if=/dev/block/sde11`) returns `EACCES` on this phone even with root; that is a Vivo kernel restriction (not an SELinux denial logged in logcat) and not a root failure. Root itself is verified through `su -c id`, Magisk daemon/app state, and the reboot checks above.

## 7. Scope and portability

This chain is specific to the V20 SE `PD2038CF_EX_A_8.9.50` build. It depends on four independent conditions, all verified on this build:

1. XBL accepts the older Vivo-signed 6.72.7 ABL for this device (the signature chain still verifies; a modified ABL does not).
2. The Vivo Nicobar Firehose loader exposes the ungated `patch` command (so EDL can overwrite ABL despite `allow_rw=0`).
3. That 6.72.7 ABL contains the `tbnz w0,#0x1f` unlock check (pre-May-2022 bug); later builds use `cbz w0`.
4. The 8.9.50 boot kernel has the exact Vivo `do_mount_check` / `su`-check byte sequences patched in section 4.2.

The same Snapdragon 665 in another phone (for example a Realme 5i) does not imply any of these. A different Vivo model/build (V30 Lite, Y11, etc.) needs its own firmware/ABL analysis, its own loader/EDL path, and its own boot-image work. No claim is made here that these steps work on any other model or build.

## 8. What did not work (dead ends)

- `fastboot flashing unlock` → `FAILED (remote: 'unknown command')`; `fastboot oem unlock` not supported by retail Vivo bootloaders.
- `adb reboot edl` / `fastboot oem reboot-edl` → no EDL entry; `oem reboot-edl` requires a Vivo-signed challenge (RSA-2048 private key unavailable). `bbk change_dload_vivo` → `FAILunknown command` in this ABL.
- Flashing a modified/signature-flipped ABL: rejected by XBL; phone dropped to EDL 9008.
- 2020 `rom_meta` ABL (4,206,592 B): XBL accepted it, but while locked it registered no `flash:`/`erase:`/unlock commands; normal boot looped at the Vivo logo.
- 8.79.22 and 8.9.50 ABLs: patched unlock check (`cbz w0`); not vulnerable to the positive-error-code bug.
- Editing `devinfo` to the unlocked profile did not unlock the phone (lock state is enforced from RPMB/TEE on this secure-boot device).
- EDL loader `program`/`read`/`erase` are blocked by `allow_rw=0`; only `patch` (8-byte sector RMW) and read-only `getsha256digest` were usable.
- Magisk v31.1: patched boot booted `magiskinit` but not `magiskd`; no working `su`.
- Magisk v24.3 manual `boot_patch.sh` without the app's install step: `magiskd` ran but app showed “Not Installed” and `su` was absent until `/data/user_de/0/com.topjohnwu.magisk/install` existed.
- Magisk v24.3 without the kernel patches: `/system/bin` bind mounts failed with `EPERM`; with only the mount patch `/system/bin/su` existed but execution returned `EPERM`.

## 9. Script testing status (honest notes)

The exact steps above were executed and verified on the phone during the original Windows PC session (2026-12-22 to 2026-12-24). The files in [`scripts/`](../scripts) were consolidated from those steps right afterwards and were **not re-run on a Vivo V20 SE in this repository form**. Before running them against your own phone:

- Run the read-only preflight first (`edl_write_abl.py --mode sha`) and confirm it matches your own stock ABL.
- Review what each script writes before letting it touch the device.
- `fb_race.py` only sends the raw USB sequence in section 3.1.
- `edl_write_abl.py` only writes the 67-sector ABL at LUN4 / sector 76294 using the loader's `patch` command and verifies every sector afterwards.
- `vivo_boot_patch.py` only reads/unpacks/repacks a local boot image through adb and never flashes.

Offline checks performed while preparing this repo: all three scripts compile; their logic was exercised against mocks replaying the recorded fastboot transcript, a simulated 67-sector EDL write with an interrupted resume, and a synthetic kernel containing the three unique byte patterns.

## 10. References

- [h4ckm310n/Unlock-Vivo](https://github.com/h4ckm310n/Unlock-Vivo) — raw-USB Vivo unlock sequence (`vivo_bsp unlock_vivo`).
- [AndroPlus](https://github.com/AndroPlus) — Vivo bootloader unlock race notes / May 2022 patch cutoff.
- [topjohnwu/Magisk](https://github.com/topjohnwu/Magisk) — Magisk v24.3; issues [#5148](https://github.com/topjohnwu/Magisk/issues/5148) (Vivo mount/su restrictions) and [#6081](https://github.com/topjohnwu/Magisk/issues/6081) (newer Magisk init.rc restriction).
- [wuxianlin/build_magisk_vivo](https://github.com/wuxianlin/build_magisk_vivo) — Vivo `do_mount_check` `/system` XOR string patch and `su` restriction research.
- [bkerler/edl](https://github.com/bkerler/edl) — EDL Sahara/Firehose client used for the ABL write.
