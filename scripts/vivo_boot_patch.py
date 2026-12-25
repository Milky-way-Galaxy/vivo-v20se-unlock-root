#!/usr/bin/env python3
"""
Apply the three Vivo 8.9.50 kernel patches to a Magisk-24.3-patched boot image.

Tested device: Vivo V20 SE PD2038CF (V2022), build PD2038CF_EX_A_8.9.50.

Input:
  stock firmware_8.9.50/boot.img patched by the official Magisk v24.3 app
  ("Select and Patch a File"), SHA-256
  0069757921d47e28ebed377bbd1b3fe9e89dc5078e167b5fe58853096bb654f7
Output:
  the same boot image with Vivo's kernel restrictions patched out, SHA-256
  e29c9b7a5eeeb9919435ea67d632c292f6346d38205eea36e88dcc9a847cb62b

The three patches (decompressed kernel, each pattern must occur exactly once):
  1. Vivo do_mount_check "/system" obfuscated string -> "/syswxl"
  2. Vivo "su" filename exec check #1: cmp 's' -> cmp 'w'
  3. Vivo "su" filename exec check #2: cmp 's' -> cmp 'w'

The script runs magiskboot on the phone over adb, because the libmagiskboot.so
inside the Magisk APK is an Android arm64 binary. It never flashes anything.

Requirements:
  - adb in PATH (or --adb), phone booted in Android with USB debugging authorized
  - magiskboot: extract lib/arm64-v8a/libmagiskboot.so from Magisk-v24.3.apk
    and pass it as --magiskboot
"""
import argparse
import hashlib
import os
import shlex
import subprocess
import sys
import tempfile

PATCHES = [
    ("Vivo do_mount_check /system -> /syswxl",
     bytes.fromhex("0092CFC2C9CDDDDA00"),
     bytes.fromhex("0092CFC2C9CEC0DB00")),
    ("Vivo su exec check #1 ('su' -> 'wu')",
     bytes.fromhex("3FCD0171C100005409054039"),
     bytes.fromhex("3FDD0171C100005409054039")),
    ("Vivo su exec check #2 ('su' -> 'wu')",
     bytes.fromhex("3FCD01712101005408054039"),
     bytes.fromhex("3FDD01712101005408054039")),
]

REF_INPUT_SHA256 = "0069757921d47e28ebed377bbd1b3fe9e89dc5078e167b5fe58853096bb654f7"
REF_OUTPUT_SHA256 = "e29c9b7a5eeeb9919435ea67d632c292f6346d38205eea36e88dcc9a847cb62b"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd, check=True, quiet=False):
    if not quiet:
        print("+ " + " ".join(shlex.quote(c) for c in cmd), flush=True)
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace")
    out = (proc.stdout or "").rstrip()
    if out and not quiet:
        print(out, flush=True)
    if check and proc.returncode != 0:
        raise RuntimeError("command failed with exit code %d: %s"
                           % (proc.returncode, " ".join(cmd)))
    return proc


def main():
    ap = argparse.ArgumentParser(
        description="Apply the Vivo V20 SE 8.9.50 kernel patches to a "
                    "Magisk-24.3-patched boot image using adb + magiskboot.")
    ap.add_argument("--image", required=True, help="Magisk-app-patched boot image")
    ap.add_argument("--magiskboot", required=True,
                    help="magiskboot binary for the phone (lib/arm64-v8a/libmagiskboot.so "
                         "from Magisk-v24.3.apk)")
    ap.add_argument("--out", default="vivo_root_boot.img", help="output image path")
    ap.add_argument("--adb", default="adb", help="adb executable (default: adb)")
    ap.add_argument("--serial", help="adb serial (-s); optional if only one device")
    ap.add_argument("--remote-dir", default="/data/local/tmp/vivo_boot_patch")
    ap.add_argument("--keep-remote", action="store_true",
                    help="keep the temporary directory on the phone")
    args = ap.parse_args()

    image = os.path.abspath(args.image)
    magiskboot = os.path.abspath(args.magiskboot)
    out_path = os.path.abspath(args.out)
    if not os.path.isfile(image):
        ap.error("--image not found: %s" % image)
    if not os.path.isfile(magiskboot):
        ap.error("--magiskboot not found: %s" % magiskboot)

    in_sha = sha256_file(image)
    in_size = os.path.getsize(image)
    print("Input : %s" % image)
    print("        %d bytes, sha256=%s" % (in_size, in_sha))
    if in_sha == REF_INPUT_SHA256:
        print("        matches the reference Magisk v24.3 patched 8.9.50 boot image.")
    else:
        print("        NOTE: differs from the reference input (%s)." % REF_INPUT_SHA256)
        print("        The kernel patterns are still checked for an exact single match,")
        print("        but this script was only verified on the reference input.")

    adb = [args.adb] + (["-s", args.serial] if args.serial else [])
    rdir = args.remote_dir.rstrip("/")

    # Quick adb connectivity check.
    proc = run(adb + ["get-state"], check=False, quiet=True)
    if proc.returncode != 0 or "device" not in (proc.stdout or ""):
        print("ERROR: no adb device in 'device' state. Output: %s"
              % (proc.stdout or "").strip())
        print("Connect the phone in Android, authorize USB debugging, or pass --serial/--adb.")
        return 1

    tmpdir = tempfile.mkdtemp(prefix="vivo_boot_patch_")
    try:
        run(adb + ["shell", "rm -rf %s && mkdir -p %s" % (rdir, rdir)])
        run(adb + ["push", image, rdir + "/boot.img"])
        run(adb + ["push", magiskboot, rdir + "/magiskboot"])
        run(adb + ["shell",
                   "cd %s && chmod 755 magiskboot && ./magiskboot unpack boot.img" % rdir])

        local_kernel = os.path.join(tmpdir, "kernel")
        run(adb + ["pull", rdir + "/kernel", local_kernel])
        with open(local_kernel, "rb") as f:
            kernel = bytearray(f.read())
        print("Unpacked kernel: %d bytes" % len(kernel))
        orig_kernel = bytes(kernel)

        for name, old, new in PATCHES:
            if len(old) != len(new):
                raise RuntimeError("internal error: patch length mismatch for %s" % name)
            hits = kernel.count(old)
            if hits != 1:
                raise RuntimeError("%s: expected exactly 1 occurrence of %s, found %d"
                                   % (name, old.hex(), hits))
            pos = kernel.find(old)
            kernel[pos:pos + len(old)] = new
            print("  patched %-42s at kernel offset 0x%x" % (name, pos))

        # Verify the result really contains the new bytes and no old bytes.
        for name, old, new in PATCHES:
            if kernel.count(old) != 0 or kernel.count(new) < 1:
                raise RuntimeError("post-patch verification failed for %s" % name)
        if bytes(kernel) == orig_kernel:
            raise RuntimeError("kernel was not modified")

        patched_kernel = os.path.join(tmpdir, "kernel.patched")
        with open(patched_kernel, "wb") as f:
            f.write(kernel)
        run(adb + ["push", patched_kernel, rdir + "/kernel"])
        run(adb + ["shell", "cd %s && ./magiskboot repack boot.img new-boot.img" % rdir])

        if not os.path.isdir(os.path.dirname(out_path)):
            os.makedirs(os.path.dirname(out_path), exist_ok=True)
        run(adb + ["pull", rdir + "/new-boot.img", out_path])

        out_sha = sha256_file(out_path)
        out_size = os.path.getsize(out_path)
        print()
        print("Output: %s" % out_path)
        print("        %d bytes, sha256=%s" % (out_size, out_sha))
        if out_size != in_size:
            print("WARNING: output size differs from input size (%d vs %d)." % (out_size, in_size))
        if in_sha == REF_INPUT_SHA256:
            if out_sha != REF_OUTPUT_SHA256:
                raise RuntimeError("output hash mismatch: got %s expected %s"
                                   % (out_sha, REF_OUTPUT_SHA256))
            print("REFERENCE OUTPUT MATCH: identical to the verified rooted boot image.")
        elif out_sha == REF_OUTPUT_SHA256:
            print("REFERENCE OUTPUT MATCH: identical to the verified rooted boot image.")
        print("Done. Nothing was flashed.")
        return 0
    finally:
        if not args.keep_remote:
            run(adb + ["shell", "rm -rf %s" % rdir], check=False, quiet=True)
        try:
            for name in os.listdir(tmpdir):
                os.remove(os.path.join(tmpdir, name))
            os.rmdir(tmpdir)
        except OSError:
            pass


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as err:
        print("ERROR: %s" % err)
        sys.exit(1)
