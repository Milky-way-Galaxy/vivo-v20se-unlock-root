#!/usr/bin/env python3
"""
Read or write the ABL partition of the Vivo V20 SE (PD2038CF) over EDL.

The stock Vivo Nicobar Firehose loader exposes an unauthenticated `patch`
command that writes 8 bytes per XML request. This tool uses it to write the
67-sector (274,432-byte) ABL at LUN 4 / start sector 76294, then verifies
every sector with getsha256digest.

It runs inside bkerler/edl (edlclient): the Firehose `cmd_xml` handler is
replaced so the normal Sahara/Firehose upload code loads the loader and then
calls do_work(fh) instead of sending the XML file.

Tested with:
  - Vivo V20 SE PD2038CF, loader V20_SE_PD2038CF.elf (Vivo Nicobar)
  - LUN 4, start sector 76294, 67 sectors (274,432 bytes)
  - bkerler/edl edlclient

Modes:
  sha    Read the flash digest of the first, second and last local sector
         and compare with the local ABL file. Run this first to confirm the
         LUN/sector mapping. Changes nothing.
  write  Write --abl to LUN 4 / start sector 76294 (or --start-index to
         resume), then verify all sectors. Refuses an unknown SHA-256 unless
         --allow-unknown is given.

This script is provided as-is for your own device; a wrong LUN/sector or a
partial write can brick it. Do not skip verification.
"""
import argparse
import hashlib
import json
import os
import re
import runpy
import sys
import time

SECTOR = 4096
PART_SECTORS = 16384
PROBE_XML_FALLBACK = '<?xml version="1.0" ?><data><query_auth_id_info /></data>'

KNOWN_SHA256 = {
    "dfd29d527c4d24f50cf46b697683b59ad400efc5242a4a678336f38d9d454fb7":
        "PD2038CF_EX_A_6.72.7 abl.elf (vulnerable unlock handler)",
    "ffe7b3cebd66fbfa2b721b0b0eeb90b67f8df6f13b0e38c020ad6da21128c2f3":
        "PD2038CF_EX_A_8.9.50 abl.elf (stock / patched)",
}

CFG = {}
RESULT = {"ok": False}


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def save_progress(next_index, total, file_sha):
    path = CFG["progress"]
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({
            "tag": "abl_write",
            "next_sector_index": next_index,
            "total": total,
            "file_sha256": file_sha,
            "time": round(time.time(), 3),
        }, f)
    os.replace(tmp, path)


def fast_xml(fh, payload, timeout=10.0):
    """Send XML and read until <response. Returns (ack_bool, raw_bytes)."""
    if isinstance(payload, str):
        payload = payload.encode("utf-8")
    fh.cdc.flush()
    fh.cdc.xmlread = True
    fh.cdc.write(payload)
    rdata = bytearray()
    t0 = time.time()
    while b"<response" not in rdata:
        try:
            tmp = fh.cdc.read(timeout=None)
        except Exception as err:  # noqa: BLE001
            return False, b"EXC:" + str(err).encode()
        if not tmp:
            if time.time() - t0 > timeout:
                break
            time.sleep(0.001)
            continue
        rdata += tmp
    m = re.search(rb'<response value="([^"]*)"', bytes(rdata))
    val = m.group(1) if m else b""
    return val.upper().startswith(b"ACK"), bytes(rdata)


def digest(fh, start_sector, count=1):
    xml = (
        '<?xml version="1.0" ?><data><getsha256digest SECTOR_SIZE_IN_BYTES="4096" '
        'num_partition_sectors="%d" physical_partition_number="%d" start_sector="%d" /></data>'
        % (count, CFG["lun"], start_sector)
    )
    ok, raw = fast_xml(fh, xml)
    m = re.search(rb'sha256="([0-9A-Fa-f]{64})"', raw)
    if m:
        return m.group(1).decode().upper()
    m = re.search(rb'([0-9A-Fa-f]{64})', raw)
    if m:
        return m.group(1).decode().upper()
    return "ERR:" + raw.decode("utf-8", "replace")[:200]


def patch8(fh, sector, offset, value):
    xml = (
        '<?xml version="1.0" ?><data><patch SECTOR_SIZE_IN_BYTES="4096" byte_offset="%d" '
        'filename="DISK" physical_partition_number="%d" size_in_bytes="8" start_sector="%d" '
        'value="0x%016x" /></data>'
        % (offset, CFG["lun"], sector, value)
    )
    return fast_xml(fh, xml)


def write_sectors(fh, data, start_index):
    """Write data[start_index:] using 8-byte Firehose patch requests.

    Returns (ok, next_index): next_index is the first sector that still needs
    to be written (0 <= next_index <= total).
    """
    total = len(data) // SECTOR
    file_sha = CFG["file_sha256"]
    done_ops = 0
    t0 = time.time()
    for si in range(start_index, total):
        save_progress(si, total, file_sha)
        sec = data[si * SECTOR:(si + 1) * SECTOR]
        target = CFG["start_sector"] + si
        for off in range(0, SECTOR, 8):
            chunk = sec[off:off + 8]
            if len(chunk) < 8:
                chunk = chunk + b"\x00" * (8 - len(chunk))
            value = int.from_bytes(chunk, "little")
            ok, raw = patch8(fh, target, off, value)
            done_ops += 1
            if not ok:
                print("PATCH FAIL at sector index %d (LUN%d sector %d), byte %d: %r"
                      % (si, CFG["lun"], target, off, raw[:300]), flush=True)
                return False, si
            if done_ops % 2048 == 0:
                dt = time.time() - t0
                rate = done_ops / dt if dt else 0.0
                print("[write] ops=%d sector=%d/%d rate=%.1f/s"
                      % (done_ops, si + 1, total, rate), flush=True)
        save_progress(si + 1, total, file_sha)
    print("[write] DONE %d sectors, %d ops in %.1f s"
          % (total - start_index, done_ops, time.time() - t0), flush=True)
    return True, total


def verify_sectors(fh, data):
    total = len(data) // SECTOR
    bad = 0
    for si in range(total):
        got = digest(fh, CFG["start_sector"] + si, 1)
        exp = hashlib.sha256(data[si * SECTOR:(si + 1) * SECTOR]).hexdigest().upper()
        if got != exp:
            bad += 1
            if bad <= 10:
                print("VERIFY MISMATCH at sector index %d (LUN%d sector %d): flash=%s expected=%s"
                      % (si, CFG["lun"], CFG["start_sector"] + si, got, exp), flush=True)
    print("VERIFY %s: %d/%d sectors match the local file"
          % ("OK" if bad == 0 else "FAIL", total - bad, total), flush=True)
    return bad == 0


def do_work(fh):
    mode = CFG["mode"]
    data = CFG["data"]
    total = len(data) // SECTOR
    print("EDL ABL tool: mode=%s lun=%d start_sector=%d"
          % (mode, CFG["lun"], CFG["start_sector"]), flush=True)

    if mode == "sha":
        indices = sorted({0, 1, total - 1})
        all_ok = True
        for si in indices:
            got = digest(fh, CFG["start_sector"] + si, 1)
            exp = hashlib.sha256(data[si * SECTOR:(si + 1) * SECTOR]).hexdigest().upper()
            ok = got == exp
            all_ok &= ok
            print("  local sector %d (LUN%d sector %d): flash=%s expected=%s %s"
                  % (si, CFG["lun"], CFG["start_sector"] + si, got, exp,
                     "OK" if ok else "DIFF"), flush=True)
        if all_ok:
            print("SHA RESULT: OK - the flash at LUN%d sector %d matches the local file"
                  % (CFG["lun"], CFG["start_sector"]), flush=True)
        else:
            print("SHA RESULT: DIFF - the partition mapping does not match. DO NOT WRITE.",
                  flush=True)
        return all_ok

    if mode == "write":
        start_index = CFG["start_index"]
        print("local file: %s  size=%d  sectors=%d  sha256=%s"
              % (CFG["abl"], len(data), total, CFG["file_sha256"]), flush=True)
        print("writing sectors %d..%d to LUN%d sectors %d..%d"
              % (start_index, total - 1, CFG["lun"],
                 CFG["start_sector"] + start_index, CFG["start_sector"] + total - 1),
              flush=True)
        ok, next_index = write_sectors(fh, data, start_index)
        if not ok:
            print("WRITE FAILED at sector index %d. The ABL partition is incomplete." % next_index,
                  flush=True)
            print("DO NOT boot or reset the phone. Power it off, re-enter EDL (short pins 3&4),",
                  flush=True)
            print("and rerun this command with --start-index %d." % next_index, flush=True)
            return False
        if not verify_sectors(fh, data):
            print("VERIFICATION FAILED. DO NOT boot the phone; re-enter EDL and write again.",
                  flush=True)
            return False
        print("SUCCESS: wrote and verified %d sectors (%d bytes), sha256=%s"
              % (total, len(data), CFG["file_sha256"]), flush=True)
        return True

    print("unknown mode: %s" % mode, flush=True)
    return False


def custom_xml(self, filename):  # noqa: ARG001
    try:
        res = do_work(self)
    except Exception:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        res = False
    RESULT["ok"] = bool(res)
    print("WORK RESULT:", res, flush=True)
    return res


def main():
    ap = argparse.ArgumentParser(
        description="Read or write the Vivo V20 SE ABL partition over EDL "
                    "using bkerler/edl and the Firehose patch command.")
    ap.add_argument("--edl-dir", required=True, help="directory containing edl.py (bkerler/edl)")
    ap.add_argument("--loader", required=True,
                    help="Firehose loader path relative to --edl-dir, e.g. "
                         "vivo_nicobar/V20_SE_PD2038CF.elf")
    ap.add_argument("--mode", choices=("sha", "write"), default="sha")
    ap.add_argument("--abl", required=True, help="local ABL image (274,432 bytes)")
    ap.add_argument("--expected-sha256", help="optional expected SHA-256 of --abl")
    ap.add_argument("--allow-unknown", action="store_true",
                    help="allow writing an ABL whose SHA-256 is not in the known list")
    ap.add_argument("--start-index", type=int, default=0,
                    help="first sector index to write (for resuming an interrupted write)")
    ap.add_argument("--lun", type=int, default=4)
    ap.add_argument("--start-sector", type=int, default=76294)
    ap.add_argument("--progress", default=None,
                    help="progress JSON path (default: ./abl_write_progress.json)")
    args = ap.parse_args()

    edl_dir = os.path.abspath(args.edl_dir)
    edl_py = os.path.join(edl_dir, "edl.py")
    abl = os.path.abspath(args.abl)
    progress = os.path.abspath(args.progress or "abl_write_progress.json")
    if not os.path.isfile(edl_py):
        ap.error("edl.py not found in --edl-dir: %s" % edl_dir)
    if not os.path.isfile(abl):
        ap.error("--abl file not found: %s" % abl)
    loader_exists = os.path.isfile(os.path.join(edl_dir, args.loader)) or os.path.isfile(args.loader)
    if not loader_exists:
        ap.error("loader not found: %s (looked relative to --edl-dir and as an absolute path)"
                 % args.loader)

    with open(abl, "rb") as f:
        data = f.read()
    if len(data) == 0 or len(data) % SECTOR != 0:
        ap.error("--abl size must be a non-zero multiple of %d bytes (got %d)" % (SECTOR, len(data)))
    total = len(data) // SECTOR
    if total > PART_SECTORS:
        ap.error("--abl is larger than the %d-sector ABL partition" % PART_SECTORS)
    if args.start_index < 0 or args.start_index >= total:
        ap.error("--start-index must be between 0 and %d" % (total - 1))
    if args.start_sector < 0 or args.start_sector + total > PART_SECTORS + 0x100000:
        ap.error("--start-sector out of range")

    file_sha = hashlib.sha256(data).hexdigest()
    print("ABL file: %s" % abl)
    print("size=%d bytes  sectors=%d  sha256=%s" % (len(data), total, file_sha))
    if file_sha in KNOWN_SHA256:
        print("recognized image: %s" % KNOWN_SHA256[file_sha])
    else:
        print("WARNING: this SHA-256 is not one of the known PD2038CF ABL images.")
        if args.mode == "write" and not args.allow_unknown:
            print("Refusing to write an unknown image without --allow-unknown.")
            return 2
    if args.expected_sha256:
        exp = args.expected_sha256.strip().lower()
        if file_sha != exp:
            print("ERROR: SHA-256 mismatch: got %s expected %s" % (file_sha, exp))
            return 2
        print("expected SHA-256 matches.")

    probe_path = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                              "probe_auth.xml"))
    if not os.path.isfile(probe_path):
        probe_path = os.path.join(os.path.dirname(progress), "probe_auth.xml")
        with open(probe_path, "w", encoding="utf-8") as f:
            f.write(PROBE_XML_FALLBACK)

    CFG.update({
        "mode": args.mode,
        "abl": abl,
        "data": data,
        "file_sha256": file_sha,
        "lun": args.lun,
        "start_sector": args.start_sector,
        "start_index": args.start_index,
        "progress": progress,
    })

    os.chdir(edl_dir)
    sys.path.insert(0, edl_dir)
    try:
        import edlclient.Library.firehose as fh_mod
    except Exception as err:  # noqa: BLE001
        print("ERROR: could not import edlclient from %s: %s" % (edl_dir, err))
        print("Install its requirements (pip install -r requirements.txt) and run again.")
        return 2

    cls = getattr(fh_mod, "firehose", None) or getattr(fh_mod, "Firehose")
    cls.cmd_xml = custom_xml
    sys.argv = ["edl.py", "xml", probe_path, "--loader=" + args.loader]
    try:
        runpy.run_path(edl_py, run_name="__main__")
    except SystemExit as exc:
        if not RESULT["ok"]:
            code = exc.code if isinstance(exc.code, int) and exc.code else 1
            return code
    return 0 if RESULT["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
