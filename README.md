# Vivo V20 SE (V2022) — bootloader unlock + Magisk root

*By u/CoffeeMilkyGalaxy on Reddit ([Milky-way-Galaxy](https://github.com/Milky-way-Galaxy) on GitHub), December 2026. If you repost or adapt this guide, please keep the credit.*

Working, verified **EDL 9008** procedure for the **Vivo V20 SE (V2022, model 2023TN, global, Android 12 / Funtouch OS 12, build `PD2038CF_EX_A_8.9.50`, Qualcomm Snapdragon 665 / `SM6125` / `trinket`)**.

Verified on real hardware on 2026-12-24:

| Check | Command | Result |
|---|---|---|
| Bootloader | `fastboot getvar unlocked` | `unlocked: yes` |
| Verified boot | `getprop ro.boot.verifiedbootstate` | `orange` |
| Root | `adb shell su -c id` | `uid=0(root) gid=0(root) groups=0(root) context=u:r:magisk:s0` |
| Magisk daemon | `adb shell magisk -v` | `24.3:MAGISK` |
| Magisk app | app info | Installed `24.3 (24300)`, Ramdisk Yes, Zygisk No |
| Persistence | reboot | root and unlock survive |

The procedure uses three pieces:

1. **Unlock:** write the Vivo-signed `PD2038F_EX_A_6.72.7` ABL over the stock 8.9.50 ABL through EDL, then trigger a positive-error-code bug in its `vivo_bsp unlock_vivo` handler.
2. **Magisk:** patch the stock 8.9.50 `boot.img` with the official Magisk app **v24.3** using its own "Select and Patch a File" flow (v31.1 did not work here, and the app flow is also required so Magisk can populate `/data/adb/magisk`).
3. **Vivo kernel patches:** patch three byte sequences in the boot kernel to bypass Vivo's `/system` mount allowlist and `su` filename checks (Magisk issue #5148). Stock Magisk 24.3 and stock `su` then work normally.

## Read this first

- **Only for your own device.** This is not a universal Vivo exploit; it is verified only on the global `PD2038CF_EX_A_8.9.50` build listed above. Other models/builds need their own analysis.
- Do **not** accept system/OTA updates while following this (or after root if you want to keep root). Updates can overwrite the boot image and patch the vulnerable bootloader path.
- EDL pin shorting and partition writes can brick the phone. Back up the stock `abl.elf` and `boot.img` first, and never skip a failed verification step.
- **No proprietary files are included in this repo** (no Vivo firmware, EDL loader, or Magisk APK). Get them from legitimate sources; hashes of what was used are listed in [docs/TECHNICAL.md](docs/TECHNICAL.md).
- Unlocking forces a factory reset. On the Vivo "abnormal state" screen, choosing `CLEAR ALL DATA` wipes userdata and keeps the bootloader unlocked; choosing `SHUT DOWN` does not undo the unlock.
- The tested phone was left running the vulnerable 6.72.7 ABL. That is sufficient for root; restoring the stock 8.9.50 ABL via the same EDL writer was not tested and would remove the vulnerable ABL.
- **Script honesty note:** the three scripts in `scripts/` are consolidated from the commands run on the phone. They compile and were exercised against local mocks (see [docs/TECHNICAL.md](docs/TECHNICAL.md) §9), but were not re-run from this repo on a phone. Run the read-only preflight first (`edl_write_abl.py --mode sha`) and read each script before letting it touch a device.

## Repository contents

- [docs/GUIDE.md](docs/GUIDE.md) — step-by-step unlock and root instructions, troubleshooting, and what did not work.
- [docs/TECHNICAL.md](docs/TECHNICAL.md) — vulnerability analysis, offsets, byte patches, hashes and verification evidence.
- `scripts/fb_race.py` — raw-USB fastboot trigger for the 6.72.7 ABL unlock bug (pyusb).
- `scripts/edl_write_abl.py` — resumable, verified EDL writer for the 67-sector (`274,432` B) ABL (LUN 4, sector `76294`), using the Firehose `patch` command via `bkerler/edl`.
- `scripts/vivo_boot_patch.py` — applies the three kernel patches to a Magisk-24.3-patched boot image via `adb` + `magiskboot`.
- `scripts/probe_auth.xml` — dummy Firehose XML used by the EDL writer.

## Quick start (see [docs/GUIDE.md](docs/GUIDE.md) for the full steps)

```bash
# 1. EDL preflight: verify the abl partition mapping (phone in EDL, stock 8.9.50 ABL local)
python3 scripts/edl_write_abl.py --edl-dir /path/to/edl --loader vivo_nicobar/V20_SE_PD2038CF.elf \
    --mode sha --abl firmware_8.9.50/abl.elf

# 2. Write the 6.72.7 ABL (67 sectors, verified per-sector)
python3 scripts/edl_write_abl.py --edl-dir /path/to/edl --loader vivo_nicobar/V20_SE_PD2038CF.elf \
    --mode write --abl firmware_6.72.7/abl.elf

# 3. Boot to fastboot (Vol Down + Power), then unlock
python3 scripts/fb_race.py
fastboot reboot bootloader
fastboot getvar unlocked        # -> unlocked: yes

# 4. After Android is set up again: install Magisk v24.3, use
#    "Select and Patch a File" on stock boot.img, pull the app-patched image,
#    then apply the Vivo kernel patches
python3 scripts/vivo_boot_patch.py --image magisk_patched-24300_XXXX.img \
    --magiskboot magiskboot --out vivo_root_boot.img
fastboot flash boot vivo_root_boot.img
```

## Credits

- **h4ckm310n** — [Unlock-Vivo](https://github.com/h4ckm310n/Unlock-Vivo), the fastboot sequence whose command order (`download:400` + 1024 zero bytes + `flash:vendor` + `vivo_bsp unlock_vivo`) is used in `fb_race.py`.
- **AndroPlus** — documentation of the Vivo bootloader-unlock race and the May 2022 patch cutoff.
- **topjohnwu** — [Magisk](https://github.com/topjohnwu/Magisk) (v24.3).
- **wuxianlin/build_magisk_vivo**, **NeonzGamingYT/vivo_magisk_build**, and Magisk issue [#5148](https://github.com/topjohnwu/Magisk/issues/5148) — Vivo kernel mount/su restriction research and the `do_mount_check` `/system` string patch.
- **bkerler** — [edlclient](https://github.com/bkerler/edl).

## License

MIT — see [LICENSE](LICENSE). Anyone reusing or reposting this guide keeps the copyright notice with credit to u/CoffeeMilkyGalaxy / Milky-way-Galaxy.
