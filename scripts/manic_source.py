#!/usr/bin/env python3
"""Prepare a Manic EMU build for the SideStore/AltStore source.

Usage: manic_source.py <in.ipa> <out.ipa> <build number> <template.json> <source.json> <download URL> [notes]

- Copies the IPA with a version that grows with every build: build N becomes version
  MAJOR.MINOR.N (2.0.2 -> 2.0.40 for build 40) and CFBundleVersion N, in the app and in
  each app extension. Every Manic build says 2.0.2, and SideStore only offers an update
  when the version (major.minor.patch) goes up; it also checks that the IPA's version and
  build match the source. The IPA is unsigned, so editing Info.plist breaks nothing;
  SideStore signs it when installing. (Manic itself only uses the version to decide when
  to refresh its bundled files and which one-time migrations to run.)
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
        names = zin.namelist()
        plists = [n for n in names if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)]
        if len(plists) != 1:
            sys.exit(f"Expected one Payload/*.app/Info.plist, found {plists}")
        info_name = plists[0]
        info = plistlib.loads(zin.read(info_name))
        original_version = str(info.get("CFBundleShortVersionString", "1.0"))
        parts = re.findall(r"\d+", original_version)
        if len(parts) < 2:
            sys.exit(f"Can't read major.minor from version {original_version!r}")
        version = f"{int(parts[0])}.{int(parts[1])}.{int(build)}"
        # The app and its extensions must keep matching versions.
        app_dir = info_name[: -len("Info.plist")]
        bundle_plists = {info_name} | {
            n for n in names
            if re.fullmatch(re.escape(app_dir) + r"(PlugIns|Extensions)/[^/]+\.appex/Info\.plist", n)
        }

        def patched(name):
            raw = zin.read(name)
            plist = plistlib.loads(raw)
            plist["CFBundleShortVersionString"] = version
            plist["CFBundleVersion"] = build
            fmt = plistlib.FMT_BINARY if raw.startswith(b"bplist") else plistlib.FMT_XML
            return plistlib.dumps(plist, fmt=fmt)

        with zipfile.ZipFile(ipa_out, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = patched(item.filename) if item.filename in bundle_plists else zin.read(item)
                # Reusing the ZipInfo keeps file modes (the app binary must stay executable).
                zout.writestr(item, data, compress_type=item.compress_type)
        info["CFBundleShortVersionString"] = version
        info["CFBundleVersion"] = build
        print(f"Version {original_version} -> {version} (build {build}), "
              f"{len(bundle_plists)} bundle(s) updated")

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
