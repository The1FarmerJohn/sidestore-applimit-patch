#!/usr/bin/env python3
"""Print the app version (CFBundleShortVersionString) of an IPA."""
import plistlib, re, sys, zipfile

with zipfile.ZipFile(sys.argv[1]) as z:
    plists = [n for n in z.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
    if len(plists) != 1:
        sys.exit(f"expected one app in the IPA, found {len(plists)}")
    version = plistlib.loads(z.read(plists[0]))["CFBundleShortVersionString"]

# This ends up in tag and file names, so accept only plain version characters
if not re.fullmatch(r"[0-9][0-9A-Za-z.+-]*", version):
    sys.exit(f"unexpected version: {version!r}")
print(version)
