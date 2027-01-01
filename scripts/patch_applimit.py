#!/usr/bin/env python3
"""
patch_applimit.py — force SideStore's app-limit off, build-agnostically.

What it does
------------
SideStore enforces the free-account "3 active apps" cap through an @objc
property `isAppLimitDisabled`. The hidden "Disable App Limit" toggle in some
builds just flips this flag; when it's true, the install/activate/refresh
paths skip the cap. This script finds that property's getter in the compiled
binary (by selector name, so it survives the offset churn between nightlies)
and patches it to return true unconditionally — the same change we validated
by hand, nothing else touched.

It does NOT touch `activeAppsLimit` (raising that number crashes the "My Apps"
view, which uses it to size the active-apps section).

Usage
-----
    python3 patch_applimit.py <input.ipa> <output.ipa>
    python3 patch_applimit.py --macho <SideStore_binary>   # patch a raw Mach-O in place

Exit codes: 0 patched, 2 selector not found (nothing to do), 3 error.
"""
import sys, os, struct, zipfile, shutil, tempfile, glob

try:
    import lief
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM, CS_OP_IMM
except ImportError:
    sys.exit("Install deps:  pip install lief capstone")

SELECTOR = b"isAppLimitDisabled"
MOV_W0_1 = 0x52800020   # mov w0, #1
RET      = 0xD65F03C0   # ret

def _seg_maps(macho):
    segs = []
    for s in macho.segments:
        segs.append((s.name, s.virtual_address, s.file_offset, s.file_size))
    return segs

def _v2o(segs, va):
    for _, a, fo, fs in segs:
        if a <= va < a + fs:
            return fo + (va - a)
    return None

def _sec(macho, name):
    for s in macho.sections:
        if s.name == name:
            return (s.virtual_address, s.offset, s.size)
    return None

def patch_macho_bytes(data: bytearray) -> list:
    """Patch isAppLimitDisabled getter(s) -> return true. Returns list of patched VAs."""
    macho = lief.parse(bytes(data))
    if macho is None:
        return []
    # thin arm64 only (SideStore device builds are thin arm64)
    if macho.header.cpu_type != lief.MachO.Header.CPU_TYPE.ARM64:
        return []
    segs = _seg_maps(macho)
    base = min(a for (_, a, _, _) in segs if a > 0)

    methname = _sec(macho, "__objc_methname")
    selrefs  = _sec(macho, "__objc_selrefs")
    if not methname or not selrefs:
        return []

    # 1) selector string VA
    mv, mo, ms = methname
    blob = bytes(data[mo:mo+ms])
    idx = blob.find(SELECTOR + b"\x00")
    if idx < 0:
        return []
    sel_va = mv + idx

    # 2) decode chained-fixup rebases on __objc_selrefs: string_va -> selref slot VA
    sv, so, ssz = selrefs
    sel_slot = None
    for i in range(0, ssz, 8):
        raw = struct.unpack_from("<Q", data, so + i)[0]
        if (raw >> 63) & 1:          # bind, skip
            continue
        target = base + (raw & 0xFFFFFFFFF)   # DYLD_CHAINED_PTR_64 rebase target
        if target == sel_va:
            sel_slot = sv + i
            break
    if sel_slot is None:
        return []

    # 3) scan relative method lists for an entry whose name -> sel_slot; get IMP
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    imp_va = None
    for secname in ("__objc_const", "__const", "__objc_methlist", "__objc_data"):
        s = _sec(macho, secname)
        if not s:
            continue
        va, off, size = s
        i = 0
        while i + 8 <= size:
            entsize, count = struct.unpack_from("<II", data, off + i)
            if (entsize & 0x80000000) and (entsize & 0xffff) == 12 and 0 < count < 20000 \
               and i + 8 + count*12 <= size:
                ent = i + 8
                for e in range(count):
                    eoff = off + ent + e*12
                    name_rel, _t, imp_rel = struct.unpack_from("<iii", data, eoff)
                    name_field_va = va + ent + e*12
                    if name_field_va + name_rel == sel_slot:
                        imp_va = (va + ent + e*12 + 8) + imp_rel
                        break
                if imp_va is not None:
                    break
                i += 8 + count*12
            else:
                i += 4
        if imp_va is not None:
            break
    if imp_va is None:
        return []

    patched = []
    def write_true(va):
        o = _v2o(segs, va)
        if o is None:
            return False
        struct.pack_into("<I", data, o,     MOV_W0_1)
        struct.pack_into("<I", data, o + 4, RET)
        patched.append(va)
        return True

    # 4) The IMP is the @objc thunk. Reproduce our validated v2: patch the INNER
    #    native getter it calls. Find it = the thunk's bl target that lands in
    #    __text proper (not in __stubs/__objc_stubs). Fall back to the thunk.
    text   = _sec(macho, "__text")
    stubs  = _sec(macho, "__stubs")
    ostubs = _sec(macho, "__objc_stubs")
    def in_sec(va, s): return s and (s[0] <= va < s[0] + s[2])

    inner = None
    o = _v2o(segs, imp_va)
    if o is not None:
        for ins in md.disasm(bytes(data[o:o+16*4]), imp_va):
            if ins.mnemonic == "bl":
                tgt = int(ins.op_str.replace("#",""), 16)
                if in_sec(tgt, text) and not in_sec(tgt, stubs) and not in_sec(tgt, ostubs):
                    inner = tgt
                    break
            if ins.mnemonic == "ret":
                break
    if inner is not None:
        write_true(inner)
    else:
        write_true(imp_va)   # fallback: patch the thunk directly
    return patched

def _is_macho(path):
    try:
        with open(path, "rb") as f:
            m = f.read(4)
        return m in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa\xcf")
    except Exception:
        return False

def patch_file(path) -> list:
    with open(path, "rb") as f:
        data = bytearray(f.read())
    patched = patch_macho_bytes(data)
    if patched:
        with open(path, "wb") as f:
            f.write(data)
    return patched

def patch_ipa(inp, outp):
    tmp = tempfile.mkdtemp(prefix="ipa_")
    try:
        with zipfile.ZipFile(inp) as z:
            z.extractall(tmp)
        total = []
        for p in glob.glob(os.path.join(tmp, "Payload", "**", "*"), recursive=True):
            if os.path.isfile(p) and _is_macho(p):
                try:
                    got = patch_file(p)
                except Exception:
                    got = []
                if got:
                    rel = os.path.relpath(p, tmp)
                    total.append((rel, got))
                    print(f"  patched {rel}: " + ", ".join(hex(v) for v in got))
        if not total:
            print("  no isAppLimitDisabled getter found in any binary")
            return 2
        # repack as a proper zip (Payload/ at root)
        if os.path.exists(outp):
            os.remove(outp)
        with zipfile.ZipFile(outp, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _d, files in os.walk(tmp):
                for fn in files:
                    full = os.path.join(root, fn)
                    z.write(full, os.path.relpath(full, tmp))
        print(f"wrote {outp}")
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def main(argv):
    if len(argv) >= 2 and argv[0] == "--macho":
        got = patch_file(argv[1])
        if not got:
            print("no getter found"); return 2
        print("patched " + ", ".join(hex(v) for v in got)); return 0
    if len(argv) != 2:
        print(__doc__); return 3
    return patch_ipa(argv[0], argv[1])

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
