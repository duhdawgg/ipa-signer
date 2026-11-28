#!/usr/bin/env python3
"""Prepare a Manic EMU build for the SideStore/AltStore source.

Usage: manic_source.py <in.ipa> <out.ipa> <build number> <template.json> <source.json> <download URL> [notes]

- Copies the IPA, setting CFBundleVersion to the build number. All builds have the same
  version string, so without this SideStore can't tell a new build is newer. The IPA is
  unsigned, so changing Info.plist breaks nothing; SideStore signs it when installing.
- Adds the build to <source.json> (created from the template if missing), newest first,
  keeping the last 5. App permissions are read from the IPA so they always match it.
"""

import datetime
import hashlib
import json
import os
import plistlib
import re
import sys
import zipfile

KEEP = 5


def main():
    if len(sys.argv) not in (7, 8):
        sys.exit(__doc__)
    ipa_in, ipa_out, build, template, source_path, url = sys.argv[1:7]
    notes = sys.argv[7] if len(sys.argv) == 8 else ""
    if not re.fullmatch(r"\d+", build):
        sys.exit(f"Build number must be digits, got {build!r}")

    with zipfile.ZipFile(ipa_in) as zin:
        plists = [n for n in zin.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
        if len(plists) != 1:
            sys.exit(f"Expected one Payload/*.app/Info.plist, found {plists}")
        info_name = plists[0]
        raw = zin.read(info_name)
        info = plistlib.loads(raw)
        fmt = plistlib.FMT_BINARY if raw.startswith(b"bplist") else plistlib.FMT_XML
        info["CFBundleVersion"] = build
        with zipfile.ZipFile(ipa_out, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = plistlib.dumps(info, fmt=fmt) if item.filename == info_name else zin.read(item)
                # Reusing the ZipInfo keeps file modes (the app binary must stay executable).
                zout.writestr(item, data, compress_type=item.compress_type)

    sha = hashlib.sha256()
    with open(ipa_out, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            sha.update(chunk)

    if os.path.exists(source_path):
        source = json.load(open(source_path))
        # Take any edits to the description, icon etc. from the template, keep the versions.
        fresh = json.load(open(template))
        versions = source["apps"][0].get("versions", [])
        source = fresh
        source["apps"][0]["versions"] = versions
    else:
        source = json.load(open(template))
    app = source["apps"][0]
    if info.get("CFBundleIdentifier") != app["bundleIdentifier"]:
        sys.exit(f"IPA bundle ID {info.get('CFBundleIdentifier')} doesn't match the source "
                 f"({app['bundleIdentifier']}).")

    version = {
        "version": str(info.get("CFBundleShortVersionString", "1.0")),
        "buildVersion": build,
        "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
        "localizedDescription": notes or f"Build {build}.",
        "downloadURL": url,
        "size": os.path.getsize(ipa_out),
        "sha256": sha.hexdigest(),
        "minOSVersion": str(info.get("MinimumOSVersion", "15.0")),
    }
    versions = [v for v in app.get("versions", []) if v.get("buildVersion") != build]
    versions.insert(0, version)
    versions.sort(key=lambda v: int(v["buildVersion"]) if str(v["buildVersion"]).isdigit() else 0, reverse=True)
    app["versions"] = versions[:KEEP]
    app["appPermissions"] = {
        "entitlements": [],  # unsigned build: no entitlements of its own
        "privacy": {k: v for k, v in sorted(info.items()) if k.startswith("NS") and k.endswith("UsageDescription")},
    }

    with open(source_path, "w") as f:
        json.dump(source, f, indent=2)
        f.write("\n")
    print(f"Added build {build} ({version['version']}, {version['size']} bytes)")
    print("Builds in source:", " ".join(v["buildVersion"] for v in app["versions"]))


if __name__ == "__main__":
    main()
