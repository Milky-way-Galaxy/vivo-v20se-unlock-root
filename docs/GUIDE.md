# Step-by-step guide — unlock and root the Vivo V20 SE (V2022)

*By u/CoffeeMilkyGalaxy on Reddit ([Milky-way-Galaxy](https://github.com/Milky-way-Galaxy) on GitHub), December 2026.*

Tested device: **Vivo V20 SE (V2022 / `2023TN`, global, Funtouch OS 12 / Android 12, build `PD2038CF_EX_A_8.9.50`, Snapdragon 665 / SM6125 `trinket`)**.

Read [README.md](../README.md) first. This procedure wipes all data, requires entering Qualcomm EDL (9008) by shorting pins/test points, and writes the bootloader partition. Only follow it on your own phone and only for the exact build above.

At the end you should have:

- `fastboot getvar unlocked` → `unlocked: yes`
- `adb shell su -c id` → `uid=0(root) gid=0(root) groups=0(root) context=u:r:magisk:s0`
- Magisk app: Installed `24.3 (24300)`, Ramdisk `Yes`, Zygisk `No`
- Root and unlock both survive a reboot (`ro.boot.verifiedbootstate=orange`, `ro.boot.flash.locked=0`)

The procedure has three stages:

1. Enter EDL 9008 and write the older Vivo-signed `PD2038F_EX_A_6.72.7` `abl.elf` over the stock 8.9.50 ABL (through the firehose loader's unauthenticated `patch` command).
2. Boot fastboot on the 6.72.7 ABL and run the raw-USB `fb_race.py` sequence to trigger the pre-May-2022 `vivo_bsp unlock_vivo` positive-return-code bug. Then choose `CLEAR ALL DATA` on Vivo's abnormal-state screen.
3. Root with Magisk v24.3: use the app's "Select and Patch a File" on the stock 8.9.50 `boot.img`, apply the three Vivo kernel patches with `vivo_boot_patch.py`, flash the resulting boot image, and grant Superuser.

> **Script note:** `scripts/fb_race.py`, `scripts/edl_write_abl.py` and `scripts/vivo_boot_patch.py` are the consolidated versions of the commands run in the tested session. They compile and were exercised against local mocks (recorded fastboot exchange, simulated EDL write with interrupt/resume, synthetic kernel bytes), but the repo scripts themselves were not re-run on a phone. Run the read-only preflight first and read each script before running it.

---

## 0. Requirements and files

### Hardware / PC

- Windows, Linux or macOS PC with Python 3, `adb` and `fastboot` (Android platform-tools).
- A working USB cable and a USB port that stays connected. EDL writes and boot-image pushes are large; USB drops during EDL can happen.
- Ability to enter **EDL (Qualcomm HS-USB QDLoader 9008, `VID_05C6 PID_9008`)** on the V20 SE. The tested phone was put in EDL by shorting **pins 3 and 4** (charging-port/test-point method) while plugging USB into the PC. `adb reboot edl` and `fastboot oem reboot-edl` did not work on this phone. Look up the V20 SE test-point procedure for your board if you are unsure.
- Qualcomm HS-USB QDLoader 9008 driver on Windows so the phone appears as a COM port in EDL.

### Files you must supply (not included in this repo)

No proprietary files are redistributed here. You need:

1. **Stock 8.9.50 firmware files**
   - `boot.img` — 100,663,296 bytes, SHA-256 `F0034D40F5AB985A42B6E791946E101238577F9235D9886616ECCB37C455231B`
   - `abl.elf` — 274,432 bytes, SHA-256 `FFE7B3CEBD66FBFA2B721B0B0EEB90B67F8DF6F13B0E38C020AD6DA21128C2F3`
   - Keep this stock `abl.elf` as your backup of the original ABL. The stock `boot.img` is needed for Magisk patching.
2. **6.72.7 firmware's `abl.elf`**
   - From a PD2038F/PD2038CF 6.72.7 firmware package (the tested package was `PD2038F_EX_A_6.72.7_vivo_qcom_LA.UM.9.11.r1-01500-NICOBAR-sm6125_split`).
   - `abl.elf` is 274,432 bytes, SHA-256 `DFD29D527C4D24F50CF46B697683B59AD400EFC5242A4A678336F38D9D454FB7`.
3. **Vivo Nicobar firehose loader** `V20_SE_PD2038CF.elf`
   - Placed under your `bkerler/edl` directory as `vivo_nicobar/V20_SE_PD2038CF.elf` (the path passed to `--loader`).
4. **Official Magisk v24.3 APK** (`Magisk-v24.3.apk`)
   - From the official release: https://github.com/topjohnwu/Magisk/releases/tag/v24.3
   - Size 10,878,069 bytes, SHA-256 `8E37F8119B03A2D3289CB8DD5B484CA67DD9E76C84B29FC9D6FE5F741A1B8916`.
   - Do not use v31.1 for this procedure (tested first and did not produce a usable root; see Troubleshooting).
5. **Python packages / tools**
   - `pyusb` for `scripts/fb_race.py` (`pip install pyusb`), plus a libusb-1.0 backend. On Windows, scrcpy ships `libusb-1.0.dll`; pass its path with `--libusb`.
   - `bkerler/edl` for `scripts/edl_write_abl.py`:
     ```bash
     git clone https://github.com/bkerler/edl.git
     pip install -r edl/requirements.txt
     ```
     Put the loader at `edl/vivo_nicobar/V20_SE_PD2038CF.elf` (or pass the path relative to `--edl-dir`).

### Back up first

- Copy the stock 8.9.50 `abl.elf` and `boot.img` somewhere safe and verify their SHA-256 hashes.
- Back up anything on the phone you care about. Unlocking wipes userdata when you clear data after the unlock; there is no way around that here.

Verify the local files before starting:

```bash
sha256sum firmware_8.9.50/abl.elf    # ffe7b3ce...1128c2f3
sha256sum firmware_6.72.7/abl.elf    # dfd29d52...9d454fb7
sha256sum firmware_8.9.50/boot.img   # f0034d40...c455231b
sha256sum Magisk-v24.3.apk           # 8e37f811...1a1b8916
```

On Windows PowerShell use `Get-FileHash <file> -Algorithm SHA256`.

---

## Stage 1 — Write the 6.72.7 ABL through EDL

### 1.1 Check the phone's current build

In Android, confirm you are on the tested build (Settings → About phone, or via ADB):

```bash
adb shell getprop ro.vivo.product.version     # PD2038CF_EX_A_8.9.50
adb shell getprop ro.build.display.id         # SP1A.210812.003 release-keys
adb shell getprop ro.product.model            # V2022
```

Do not accept any system update before or during this process.

### 1.2 Enter EDL (9008)

1. Power the phone off completely.
2. Use your V20 SE EDL/test-point method (on the tested phone: short pins 3 and 4 while plugging USB into the PC).
3. Confirm the PC sees the phone as **Qualcomm HS-USB QDLoader 9008** (Windows Device Manager COM port, or `lsusb` showing `05c6:9008` on Linux).
4. Keep the phone connected and still.

### 1.3 Preflight: verify the ABL partition mapping (read-only)

This compares the flash digests of the first, second and last local sectors with the stock 8.9.50 `abl.elf`. It changes nothing.

```bash
python3 scripts/edl_write_abl.py \
    --edl-dir /path/to/edl \
    --loader vivo_nicobar/V20_SE_PD2038CF.elf \
    --mode sha \
    --abl firmware_8.9.50/abl.elf
```

Expected result:

- local sectors `0`, `1`, `66` match flash at `LUN4` sectors `76294`, `76295`, `76360`
- `SHA RESULT: OK - the flash at LUN4 sector 76294 matches the local file`

If it reports `DIFF`, **stop**. Do not write anything; the partition mapping or the firmware file is wrong.

### 1.4 Write the 6.72.7 ABL (67 sectors)

```bash
python3 scripts/edl_write_abl.py \
    --edl-dir /path/to/edl \
    --loader vivo_nicobar/V20_SE_PD2038CF.elf \
    --mode write \
    --abl firmware_6.72.7/abl.elf
```

What it does:

- Recognizes the local file SHA-256 `dfd29d52...9d454fb7` as the 6.72.7 ABL; unknown images are refused unless `--allow-unknown` is supplied.
- Writes 274,432 bytes in 67 sectors using 8-byte Firehose `patch` requests at LUN 4, start sector 76294 (34,304 patch operations, roughly 23 seconds at the observed ~1500 ops/s).
- Saves progress to `abl_write_progress.json` in the current directory (or `--progress PATH`).
- After writing, verifies every one of the 67 sectors with `getsha256digest` against the local file.

Expected final output includes:

```text
VERIFY OK: 67/67 sectors match the local file
SUCCESS: wrote and verified 67 sectors (274432 bytes), sha256=dfd29d527c4d24f50cf46b697683b59ad400efc5242a4a678336f38d9d454fb7
```

**If USB drops during the write** (this happened on the tested phone after sector 48 with a USB pipe error):

- Do not boot or reset the phone with a partial ABL.
- Re-enter EDL (power off, short pins 3 & 4 while plugging USB).
- Read `next_sector_index` from `abl_write_progress.json` (it was `48` in the tested run) and resume:
  ```bash
  python3 scripts/edl_write_abl.py \
      --edl-dir /path/to/edl \
      --loader vivo_nicobar/V20_SE_PD2038CF.elf \
      --mode write \
      --abl firmware_6.72.7/abl.elf \
      --start-index 48
  ```
- The script finishes the remaining sectors and then verifies the whole 67-sector partition. Only continue after `VERIFY OK` and `SUCCESS`.

### 1.5 Reset the phone from EDL

From the `edl` directory (the session used):

```bash
python3 edl.py reset --loader=vivo_nicobar/V20_SE_PD2038CF.elf
```

A USB pipe error on reset is normal; the phone should reboot. In the tested run, Android booted normally on the Vivo-signed 6.72.7 ABL (still locked, data intact), which confirms XBL accepted the older signed ABL.

---

## Stage 2 — Trigger the unlock bug and clear data

### 2.1 Boot to fastboot

With the phone booted (or powered off), hold **Volume Down + Power** to enter fastboot. Confirm on PC:

```bash
fastboot devices
fastboot getvar unlocked      # expect: unlocked: no
fastboot oem device-info      # Device unlocked: false (expected at this point)
```

Use the exact same USB setup as before. Close any other `fastboot` or `adb` process so pyusb can claim the interface.

### 2.2 Run the raw-USB unlock sequence

```bash
python3 scripts/fb_race.py
```

On Windows, if pyusb cannot load libusb automatically:

```bash
python3 scripts/fb_race.py --libusb "C:\path\to\libusb-1.0.dll"
```

Example tested libusb location from the original session: `C:\Program Files\scrcpy-win64-v3.3.4\libusb-1.0.dll`.

The script sends these raw fastboot packets directly to interface `18d1:d00d` (no fastboot binary required):

```text
getvar:has-slot:vendor    -> FAILGetVar Variable Not found
getvar:max-download-size  -> OKAY805306368
getvar:is-logical:vendor  -> FAILGetVar Variable Not found
download:400              -> DATA400 (hex 0x400 = 1024 bytes)
1024 zero bytes           -> OKAY
flash:vendor              -> FAILunknown command
vivo_bsp unlock_vivo      -> OKAY rebooting bootloader
```

A successful run prints `SUCCESS: the ABL replied OKAY to vivo_bsp unlock_vivo.`

### 2.3 Verify the unlock and refresh the cached variable

After the exploit, the device may still report `unlocked: no` for `getvar unlocked` because the variable is cached at bootloader start. Check the live bootloader state instead:

```bash
fastboot oem device-info     # expect: Device unlocked: true, Device critical unlocked: true
fastboot reboot bootloader
fastboot getvar unlocked     # expect: unlocked: yes
fastboot oem device-info     # Device unlocked: true, Device critical unlocked: true
```

Only treat it as unlocked after `fastboot reboot bootloader` shows `unlocked: yes`.

### 2.4 The "machine is abnormal" / data-conflict screen

When you reboot toward Android, Vivo's recovery shows an "abnormal state" warning explaining that the bootloader is unlocked and old encrypted userdata cannot be read. The tested UI has two options:

- `CLEAR ALL DATA`
- `SHUT DOWN`

Use the volume keys to highlight **CLEAR ALL DATA** and Power to confirm (confirm again if asked). **SHUT DOWN does not undo the unlock** (the unlock state is already persisted in flash), it just leaves you on the same warning next boot.

After `CLEAR ALL DATA`, the phone wipes userdata and boots fresh Android 12 / Funtouch OS 12, still build `PD2038CF_EX_A_8.9.50`, with the bootloader still unlocked and the 6.72.7 ABL in flash.

### 2.5 Fresh Android setup

1. Complete the setup wizard. **Skip every system/OTA update prompt** — stay on `PD2038CF_EX_A_8.9.50`.
2. Enable Developer options: Settings → System management/About phone → tap **Build number** 7 times.
3. Enable **USB debugging** in Developer options.
4. Connect USB to the PC, tap **Allow** on the "Allow USB debugging?" prompt (check "Always allow from this computer").
5. Verify on PC:
   ```bash
   adb devices -l
   adb shell getprop ro.boot.verifiedbootstate   # orange
   adb shell getprop ro.boot.flash.locked        # 0
   ```

---

## Stage 3 — Magisk root (v24.3 + three kernel patches)

The root sequence uses the official Magisk v24.3 app to patch the stock 8.9.50 `boot.img`, then patches Vivo's kernel restrictions in that boot image, then flashes it.

### 3.1 Install Magisk v24.3 and patch `boot.img` in the app

```bash
adb install -r Magisk-v24.3.apk
adb push firmware_8.9.50/boot.img /sdcard/Download/boot.img
```

On the phone, open **Magisk** (v24.3):

1. Home → **Install** → **Select and Patch a File**.
2. Pick `Download/boot.img` (the stock 8.9.50 image).
3. Wait for "All done!". The output is written to `/sdcard/Download/magisk_patched-24300_XXXX.img`.

This app flow matters for two reasons:

- It produces the Magisk-patched boot image from the stock image.
- The v24.3 app extracts its binaries into `/data/user_de/0/com.topjohnwu.magisk/install`; on the next boot, Magisk's `magisk_env()` copies them into `/data/adb/magisk`. If you only run the manual `boot_patch.sh` without ever running this app flow, `magiskd` can start but the app stays "Not Installed" and no `su` is exposed.

Pull the app-patched image and check its hash:

```bash
adb shell ls -l /sdcard/Download
adb pull /sdcard/Download/magisk_patched-24300_XXXX.img magisk_patched.img
sha256sum magisk_patched.img
# Expected with the stock 8.9.50 boot.img + Magisk v24.3:
# 0069757921d47e28ebed377bbd1b3fe9e89dc5078e167b5fe58853096bb654f7
```

If your hash differs, the script in the next step will still verify the exact kernel patterns and warn, but do not flash anything unless the build matches `PD2038CF_EX_A_8.9.50`.

### 3.2 Extract `magiskboot` for the phone

Magisk's `libmagiskboot.so` is an Android arm64 executable. Extract it from the APK:

```bash
python3 - <<'PY'
import zipfile
z = zipfile.ZipFile('Magisk-v24.3.apk')
open('magiskboot', 'wb').write(z.read('lib/arm64-v8a/libmagiskboot.so'))
PY
```

(Or on Linux/macOS: `unzip -p Magisk-v24.3.apk lib/arm64-v8a/libmagiskboot.so > magiskboot`.)

### 3.3 Apply the three Vivo kernel patches

Keep the phone connected in Android with USB debugging authorized:

```bash
python3 scripts/vivo_boot_patch.py \
    --image magisk_patched.img \
    --magiskboot magiskboot \
    --out vivo_root_boot.img
```

Add `--serial <device-serial>` if more than one adb device is attached, and `--adb /path/to/adb` if `adb` is not in PATH.

What the script does:

1. Pushes `magisk_patched.img` and `magiskboot` to `/data/local/tmp/vivo_boot_patch`.
2. Runs `./magiskboot unpack boot.img` on the phone and pulls the unpacked `kernel`.
3. Applies three exact hex patches (each pattern must occur exactly once):
   - `Vivo do_mount_check /system -> /syswxl` at kernel offset `0x175c068` (1 hit).
   - `Vivo su exec check #1` at kernel offset `0x403dec` (1 hit).
   - `Vivo su exec check #2` at kernel offset `0x403e88` (1 hit).
4. Pushes the patched kernel back, runs `./magiskboot repack boot.img new-boot.img`, and pulls the result to `--out`.
5. Verifies the output hash against the reference result when the input matches the reference app-patched image, and cleans up the temporary directory on the phone. Nothing is flashed.

Expected output ends with:

```text
Output: .../vivo_root_boot.img
        ... sha256=e29c9b7a5eeeb9919435ea67d632c292f6346d38205eea36e88dcc9a847cb62b
REFERENCE OUTPUT MATCH: identical to the verified rooted boot image.
Done. Nothing was flashed.
```

### 3.4 Flash the rooted boot image

```bash
adb reboot bootloader
fastboot devices
fastboot getvar unlocked        # unlocked: yes
fastboot flash boot vivo_root_boot.img
fastboot reboot
```

Wait for Android to boot (first boot can take a minute).

### 3.5 Grant Superuser and verify root

1. Open the **Magisk** app on the phone.
   - Home should show Magisk Installed `24.3 (24300)`, Ramdisk `Yes`, Zygisk `No`.
   - Open the **Superuser** tab and enable **Shell** (`com.android.shell`), or run `adb shell su -c id` and approve the prompt on the phone.
2. Verify from PC:
   ```bash
   adb shell su -c id
   # uid=0(root) gid=0(root) groups=0(root) context=u:r:magisk:s0

   adb shell magisk -v
   # 24.3:MAGISK

   adb shell getprop ro.boot.verifiedbootstate   # orange
   adb shell getprop ro.boot.flash.locked        # 0
   ```
3. Reboot and verify persistence:
   ```bash
   adb reboot
   # wait for boot
   adb shell su -c id                            # uid=0(root) ...
   adb reboot bootloader
   fastboot getvar unlocked                      # unlocked: yes
   ```
4. Optional: run Root Checker Basic; it should report "Root access is properly installed".

Root only survives if you keep the patched boot image and the unlocked bootloader. **Do not install system/OTA updates** if you want to keep root; an update can overwrite `boot` and may replace the 6.72.7 ABL.

---

## Troubleshooting

### EDL / firehose

**Phone not detected in EDL**
- Confirm `05c6:9008` (Windows: Qualcomm HS-USB QDLoader 9008 COM port; Linux: `lsusb`). Re-do the pin 3 & 4 short while plugging USB; try a different USB port/cable (USB 2.0 ports are often more reliable).
- `adb reboot edl` and `fastboot oem reboot-edl` do not work on this phone (the latter requires a Vivo-signed challenge). Use the physical EDL method.

**`edl_write_abl.py` cannot import edlclient / loader not found**
- `--edl-dir` must point to the directory containing `edl.py` (your bkerler/edl checkout that has its requirements installed).
- Put the loader at `<edl-dir>/vivo_nicobar/V20_SE_PD2038CF.elf` or pass the correct path relative to `--edl-dir` via `--loader`.
- Install bkerler/edl's requirements in the same Python environment (`pip install -r requirements.txt`).

**USB pipe error / disconnect during write**
- Re-enter EDL and resume with `--start-index <next_sector_index>` from `abl_write_progress.json`. Do not boot the phone with a partially written ABL.
- In the tested run, the first write stopped at sector 48; resuming with `--start-index 48` wrote the remaining 19 sectors and verified all 67/67.

**`SHA RESULT: DIFF` or verify mismatch**
- Stop. Do not boot. Re-check the local `abl.elf` hash and the device model/build. Never touch LUN 0/GPT; the ABL is LUN 4, start sector 76294.

### Fastboot / unlock trigger

**`fb_race.py` says fastboot USB device not found**
- Phone must be in bootloader fastboot mode (Vol Down + Power), showing `18d1:d00d` on USB (`fastboot devices` should list it).
- Close any other process holding the fastboot interface. On Windows pass `--libusb` to `libusb-1.0.dll` (for example from scrcpy).

**`vivo_bsp unlock_vivo` returns FAIL**
- The phone is not running the vulnerable 6.72.7 ABL, or is still locked on a patched ABL. Re-check the EDL write verification and `fastboot getvar version-bootloader`/`product`.
- In the tested run, `flash:vendor` itself replied `FAILunknown command` while locked; that is expected — the trigger is the following `vivo_bsp unlock_vivo` replying `OKAY rebooting bootloader`.

**`fastboot getvar unlocked` still says `no` immediately after the trigger**
- The variable is cached at bootloader startup. Run `fastboot oem device-info` (should say Device unlocked: true), then `fastboot reboot bootloader`, then `fastboot getvar unlocked` (should say `yes`).

**The abnormal-state / data-conflict screen appears**
- This is expected after unlocking an encrypted-userdata phone. Pick **CLEAR ALL DATA** (Volume keys + Power). `SHUT DOWN` does not revert the unlock; it only turns the phone off and it will show the same screen next boot.

### Magisk / root

**Magisk app says "Not Installed" or Ramdisk Yes, and `su` is missing**
- You used Magisk v31.1 or patched manually without the app install step. Install official **Magisk v24.3**, run its **Install → Select and Patch a File** once on the stock 8.9.50 `boot.img` (this creates `/data/user_de/0/com.topjohnwu.magisk/install` and lets `magisk_env()` populate `/data/adb/magisk` on next boot), then rebuild `vivo_root_boot.img` from that app-patched image.
- Magisk v31.1 was tried on this phone and did not produce a working magiskd/su; v24.3 is the tested version.

**`/system/bin/su` missing, or Magisk log shows mount `EPERM` on `/system/bin`**
- The `/system` mount check patch is missing. Re-run `vivo_boot_patch.py` on the Magisk v24.3 app-patched boot image and check that all three patches report 1 hit and that the output hash matches `e29c9b7a...847cb62b`.
- To inspect Magisk's log on the phone, a temporary `overlay.d/debug.rc` service in a debug boot was used during development to copy `/cache/magisk.log` to `/data/local/tmp`. Normal `adb shell` cannot read `/cache/magisk.log`.

**`/system/bin/su` exists but executing it says `Operation not permitted` (EPERM)**
- This is Vivo's `su` filename exec check. Both `su` exec patches (#2 and #3) must be applied. Using only patch #1 makes `/system/bin/su` appear but still blocks executing it; `/system/bin/magisk` works.

**`su` works but `su -c id` says `Permission denied` (not EPERM)**
- That is Magisk Superuser approval, not a kernel block. Open Magisk → Superuser → enable Shell (`com.android.shell`), or approve the on-screen prompt.

**Zygisk shows No**
- Expected on Magisk v24.3 here; v24.3 is only used to get Magisk + `su` working with these Vivo restrictions. Do not enable/install modules you do not need.

**Do not restore the stock 8.9.50 ABL unless you know what you are doing**
- The tested phone is left on the 6.72.7 ABL. `edl_write_abl.py` knows the stock 8.9.50 ABL hash, but restoring it was not tested and would remove the vulnerable unlock path. Keep your verified stock `abl.elf` backup safe.

---

## What did not work (dead ends)

These were tried or verified dead during the original sessions; they are listed so you do not waste time or brick your phone:

- `fastboot flashing unlock` → `FAILED (remote: 'unknown command')` on the retail Vivo bootloader.
- `fastboot oem unlock` / standard fastboot Vivo unlock commands are not supported (the Vivo command table uses `vivo_bsp unlock_vivo` / `bbk unlock_vivo`).
- `adb reboot edl` and `fastboot oem reboot-edl` — no EDL route; `oem reboot-edl` requires a Vivo-signed challenge (RSA-2048 private key, dead end).
- `bbk change_dload_vivo` → `FAILunknown command` (not in this ABL's command table).
- Patching the current 8.9.50 ABL directly / flashing a modified ABL: XBL RSA-verifies ABL. A signature-flipped ABL test was rejected and the phone dropped to EDL 9008; it did not boot.
- A 2020/old ABL (from `rom_meta`, 4,206,592 bytes, SHA-256 `2b1cebc8...bfda8e3a`): XBL accepted it, but it has no `flash:` / `erase:` / unlock commands while locked; normal boot looped at the Vivo logo. Dead end.
- 8.79.22 ABL (2022-09-07, SHA-256 `e6b270c9...f78cfbfd`) and 8.9.50 ABL: patched unlock verifier (`cbz w0`, only return 0 succeeds). Not vulnerable to the positive-error-code bug.
- EDL loader's `program`, `read` and `erase` commands are blocked unless the loader's `allow_rw` flag is set (Vivo authentication); `firmwarewrite` is slot-only. Only `patch` is ungated.
- Magisk v31.1 manual boot patch: booted the patched kernel but did not give a working magiskd/app/su on this Vivo Android 12 kernel.
- Manual Magisk v24.3 `boot_patch.sh` without using the Magisk app once: magiskd ran as root but app showed Installed N/A and `su` was missing because `/data/user_de/0/com.topjohnwu.magisk/install` did not exist.
- Magisk v24.3 without the kernel patches: `/system/bin` bind mounts failed with EPERM; after only the `/system` mount patch, `/system/bin/su` existed but execution gave EPERM. All three kernel patches were required.

## Credits and references

- [h4ckm310n/Unlock-Vivo](https://github.com/h4ckm310n/Unlock-Vivo) — original raw-USB fastboot unlock sequence for the Vivo `vivo_bsp unlock_vivo` path.
- [AndroPlus](https://github.com/AndroPlus) — Vivo bootloader unlock race notes and the pre-May-2022 / post-May-2022 ABL patch cutoff.
- [topjohnwu/Magisk](https://github.com/topjohnwu/Magisk) v24.3 and Magisk issues [#5148](https://github.com/topjohnwu/Magisk/issues/5148) (Vivo mount/su restrictions) and [#6081](https://github.com/topjohnwu/Magisk/issues/6081) (Vivo init.rc / newer Magisk).
- [wuxianlin/build_magisk_vivo](https://github.com/wuxianlin/build_magisk_vivo) — Vivo `do_mount_check` `/system` hex patch and `su` restriction research.
- [bkerler/edl](https://github.com/bkerler/edl) — EDL/Sahara/Firehose client used for the ABL write.

See [TECHNICAL.md](TECHNICAL.md) for offsets, hashes and exact verification transcripts.
