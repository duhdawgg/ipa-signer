# ipa-signer: handoff notes

Signs IPAs with the owner's paid Apple Developer account and serves an itms-services install
page on GitHub Pages, so apps install on the iPhone with no computer. Owner is on an iPhone
(no Mac, no PC). Setup guide for the owner: `README.md`.

- `.github/workflows/sign-ipa.yml`: manual (IPA link, or empty = newest `build-N` release of
  `duhdawgg/manic-emu-QoL-changes`, read with the `MANIC_TOKEN` secret) and hourly (signs a new
  Manic build only if `sources.json` on the `apps` branch doesn't have that tag yet).
- `scripts/prepare.py`: App Store Connect API (cert, devices, bundle IDs, capabilities, profiles).
  Tested against a mock API only; the real API is untested until the first run.
- zsign v1.1.3 pinned by commit; built on the runner, cached.
- Branches written by CI: `signing-state` (Fernet-encrypted cert key, key derived from the .p8),
  `apps` (Pages site: index.html, apps.json, manifests/, icons/, sources.json).
  Signed IPAs: release `signed-apps`, asset `<bundle id>-<run>.ipa`.
- Bundle ID = `<original>.<TEAMID>`; each extension gets its own bundle ID + profile.
- `.github/workflows/manic-source.yml` (hourly + manual, needs only `MANIC_TOKEN`): copies new
  Manic `build-N` IPAs to release `manic-builds` (keeps 5) and writes the SideStore/AltStore source
  `altstore.json` on the `apps` branch (`scripts/manic_source.py`, template `sources/manic.json`).
  Each copy gets version MAJOR.MINOR.N (2.0.2 -> 2.0.40 for build 40) and CFBundleVersion N, in
  the app and its extensions: SideStore only offers an update when major.minor.patch goes up
  (InstalledApp.hasUpdate), and VerifyAppOperation checks the IPA's version and build against
  the source. Manic turns its version into a number by dropping the dots (2.0.40 -> 2040) to
  decide when to refresh System.core and which one-time migrations to run.
- Repo must stay public (iOS downloads the manifest and IPA without auth).

Working style: verify everything you can, short plain answers (owner reads on a phone).
