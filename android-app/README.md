# LabMS Android App — How to Use

## What this is

LabMS packaged as a real Android app (TWA — Trusted Web Activity).
It opens your live LabMS server fullscreen, with no browser bars —
looks and behaves like a native app.

## Install on a phone (first time)

1. On the phone, open this link and download `LabMS.apk`:

   https://github.com/muhammadk32/lims/releases/download/android-v1.0/LabMS.apk

   (Release page: https://github.com/muhammadk32/lims/releases/tag/android-v1.0)

2. Tap the downloaded APK → allow "Install unknown apps" if Android asks.
3. Open **LabMS** → log in. Done.

> The app loads your live server — it is NOT an offline copy.
> The LabMS PC must be running (`lims.bat`) for the app to work.

## The permanent app URL

    https://admin-adl.tail284bdb.ts.net

This never changes. `lims.bat` starts a Tailscale Funnel automatically
on every launch, so this URL works from any phone on any network
(Wi-Fi or mobile data) as long as the LabMS PC is on.

Other access channels (same `lims.bat` run):

| Channel              | URL                                  |
|----------------------|--------------------------------------|
| This PC (Chrome)     | https://localhost:5000               |
| Same Wi-Fi phone     | https://192.168.1.74:5000            |
| Anywhere / APK / PWA | https://admin-adl.tail284bdb.ts.net  |

## PWA alternative (no APK needed)

On any phone browser, open the permanent URL → log in →
Chrome ⋮ menu → **Install app** / "Add to Home screen".
Works because the URL has a valid certificate + service worker.

## Updating the app

1. Make sure `lims.bat` is running (app URL must be live).
2. Go to https://www.pwabuilder.com → enter the permanent URL →
   **Package for Android** → download the new zip.
3. **IMPORTANT:** upload your existing `signing.keystore` when
   PWABuilder asks for a signing key — do NOT let it generate a new one.
4. Publish the new APK as a new GitHub Release (or replace the asset).
5. Phones update by installing the new APK over the old one.

## Files in this folder

| File                  | Purpose                                   | In git? |
|-----------------------|-------------------------------------------|---------|
| `LabMS.apk`           | Installable Android app                   | yes     |
| `assetlinks.json`     | Android verification (already live)       | yes     |
| `signing.keystore`    | App signing key — **BACK UP OFFLINE**     | NO      |
| `signing-key-info.txt`| Keystore passwords                        | NO      |

## ⚠️ Keystore warning

`signing.keystore` + `signing-key-info.txt` are SECRET.
- Keep a backup on Google Drive / USB — if lost, every phone must
  uninstall and reinstall the app for updates to work.
- Never share them; anyone with them can push fake "updates".
- They are gitignored — do not commit them.
