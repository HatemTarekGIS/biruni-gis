# Releasing Biruni GIS

## 1. Prepare

1. Set `VERSION` in `app/plugins/biruni/version.py` (and `REPO` once the GitHub
   repository exists - it turns on update notices and problem-report links).
2. Run every test in `tests/` (see CONTRIBUTING.md) and the string check.
3. Build: `powershell -ExecutionPolicy Bypass -File scripts\build.ps1`
   → `dist\Biruni-GIS-<version>-Setup.exe` and its `.sha256`.

4. Start the packaged copy itself and open every command (the tests do not see a panel that stays empty in the real
   app); never on the user's screen: `scripts/dev/hidden_app.py`.
5. Refresh the code map: `engine\bin\python-qgis.bat scripts\dev\mindmap.py`.

## 2. Code signing (removes the "Windows protected your PC" warning)

Free for open-source projects through the **SignPath Foundation**
(https://signpath.org). First application (December 2026): declined for now, because the project does not have enough
public visibility yet (stars, articles, discussions); they invite a new application later. One-time steps:

1. Publish the source on GitHub with an OSI licence (GPL-2.0-or-later ✓).
2. Add a *Code signing policy* section to the README (who signs, from which
   build) - SignPath asks for it.
3. Apply at https://signpath.org/apply and connect the repository.
4. Signing then runs in CI on the built installer.

### Building in CI (GitHub Actions)

`.github/workflows/build-installer.yml` builds the installer on a GitHub-hosted Windows runner (manual run, or a
pushed `v*` tag whose number equals `VERSION`). It runs `scripts/fetch_build_inputs.ps1` (downloads the QGIS
MSI, the tool zips, the Shapely wheel and Inno Setup, each checked against a pinned sha256) and then
`scripts/build.ps1`, and uploads the unsigned `Setup.exe` + `.sha256` as a workflow artifact. The SignPath step is
a commented placeholder in that file. The same fetch script works locally:
`powershell -ExecutionPolicy Bypass -File scripts\fetch_build_inputs.ps1`. To move to another QGIS release, change
the `$Msi` block at the top of the fetch script.

### Newer engine packages (security fixes)

`scripts/engine-packages.txt` names single OSGeo4W packages that replace the ones of the QGIS MSI (Qt 6.11.3, OpenSSL,
Pillow and the libraries that read other people's files: GDAL, PROJ, GEOS, SQLite, expat, curl, Python and others).
Before every full installer look at https://www.qt.io/blog/tag/security-advisory, at the server's `setup.ini` for
newer ones, and at the releases of the tools in `engine-tools.txt`.

* Check each new archive against the size and hash in `setup.ini`, then write its sha256 in the list. The server keeps
  only the current and the previous version: keep the archives in `_downloads\osgeo4w`. CI downloads them from the
  server, so a tag built long after the list was written can fail there on a package the server has dropped.
* Packages built against each other move together (the GDAL packages with `arrow-cpp`, the PROJ packages, `curl` with
  its certificates, the Qt packages).
* Try the engine without making an installer: `scripts\build.ps1 -StageOnly -OutDir <folder>` (add
  `-Downloads D:\Biruni-GIS\_downloads` from a worktree).
* Then run `python scripts\dev\check_links.py <folder>\stage\engine` and the whole test suite on the new engine. A
  library that asks for a function its neighbour does not have shows in the first, QGIS parts built for one exact Qt
  in the second (`patch_engine.py`, point 6).

### The released file and its provenance

The attestation is made by the CI run and is of that run's file. So the release asset should be the `Setup.exe` and
`.sha256` downloaded from the workflow run of the version's tag, not a copy built on a PC: then
`gh attestation verify Biruni-GIS-<version>-Setup.exe --repo HatemTarekGIS/biruni-gis` answers for it.

For a local certificate instead, set `BIRUNI_SIGN_CMD` before building, e.g.

```powershell
$env:BIRUNI_SIGN_CMD = 'signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a "{file}"'
```

## 3. Publish

```powershell
gh release create v<version> dist\Biruni-GIS-<version>-Setup.exe dist\Biruni-GIS-<version>-Setup.exe.sha256 `
   docs\guide\Biruni-GIS-Guide-ar.pdf `
   --title "Biruni GIS <version>" --notes-file docs\release-notes-<version>.md
```

Rebuild the Arabic guide first if the app changed: `engine\bin\python-qgis.bat docs\guide\build_guide.py`.

Biruni GIS checks `https://api.github.com/repos/<REPO>/releases/latest` once a
day and shows a *Download* notice when the tag (`v<version>`) is newer.

## 4. winget

1. Update `packaging/winget/<version>/`: `PackageVersion`, `InstallerUrl` (the
   release asset URL) and `InstallerSha256` (from the `.sha256` file).
2. Validate: `winget validate packaging\winget\<version>`
3. Submit with `wingetcreate submit packaging\winget\<version>` (or a pull
   request to https://github.com/microsoft/winget-pkgs).

## Installer size

The installer carries the QGIS engine without the parts nothing loads (`scripts/trim_engine.py`): 295 MB since 0.5.3. ECW, MrSID and
the Oracle client are removed (`scripts/engine-exclude.txt`) because their
licences do not allow redistribution.

## Security notes

* **Secrets on the PC use Windows DPAPI.** The bridge key, the own-tunnel token, the mailbox secret, the handover
  private key, the ArcGIS password/API key, the dashboard seed and the room keys are wrapped with
  `CryptProtectData` (`field_photos/tunnel.py: protect`). That keeps them from other Windows users and from a
  copied profile, but any program running as the same Windows user can unwrap them: this is the normal trade-off
  of DPAPI, not a defect. Do not keep a secret in a project folder that is mirrored or synced. Off Windows
  `protect()` falls back to plain base64 (the engine is Windows-only, so this only matters in tests).
* **Two update lists.** Versions up to 0.5.0 read `updates/manifest.*` and download one file at a time; later ones read
  `updates/latest.*` and download several at once, going on from where they stopped. A normal release writes the same
  version into both. `--step FOLDER` puts a small version (0.4.1 with only the new downloader, called 0.4.2) into
  `manifest.*`, so that old copies reach the newest version quickly. Copies of 0.5.0 itself see nothing new while the step is
  there: the next release goes out without `--step`. Both lists must keep the same `seq` (the script does it).
* **Update signing.** `scripts/publish_update.py` signs the manifest with every `--key` given; the default is the
  existing key file. Rotation rules are in that script's docstring: the pinned public keys live in
  `app/plugins/biruni/version.py` (`UPDATE_KEYS`, `UPDATE_KEYS_REVOKED`). `--protect-key` seals the key file with a
  passphrase (scrypt + AES-GCM); an unprotected hex key file still works with no prompt.
* **cloudflared** is pinned by version and SHA-256 in `field_photos/tunnel.py` (`PINNED`). To move to a newer
  version: download it, check its Cloudflare signature, then change the version, size and hash together.
* **Developer settings** (`BIRUNI_UPDATES`, `BIRUNI_TOOLS`, `BIRUNI_BRIDGE_*`, `BIRUNI_DRIVE_*` and others) are not
  passed on by the released launcher; they work only in the development launcher (`scripts\build.ps1 -Dev`).
