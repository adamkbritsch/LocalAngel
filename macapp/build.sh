#!/bin/bash
set -e
# Forked from Visionary's macapp/build.sh. Same shape — compile to a temp path first so a build
# error never wrecks the working app, assemble the bundle by hand, sign with a STABLE self-signed
# identity so TCC grants survive rebuilds — with one correction: an explicit -target.
#
# Visionary's binary is stamped minos 16.0 against a 15.5 SDK while its own Info.plist claims
# LSMinimumSystemVersion 13.0, because swiftc defaults the deployment target to the HOST OS. On a
# newer Mac that produces a binary the plist says will run on machines it cannot.
#
# Adding -target immediately proved the point: at 13.0 the build FAILS on
# onChange(of:initial:_:), which is macOS 14+ and is used by the SteelBar lifted from Visionary.
# So Visionary's own app would not launch on the macOS 13 its plist advertises. 14.0 is the real
# floor for this code, and declaring it is the honest fix rather than letting the host decide.
ROOT="${DISCRETION_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
APP="$ROOT/Expurgate.app"
TMP="$(mktemp -d)"
BIN="$TMP/Expurgate"
[ -f "$ROOT/.env" ] && . "$ROOT/.env"
BUNDLE_ID="${BUNDLE_ID:-com.adambritsch.discretion}"
MIN_MACOS="${MIN_MACOS:-14.0}"
VERSION="${DISCRETION_VERSION:-0.1}"

# NO ENGINE IN THE BUNDLE (user-dictated 2026-12-27: "the entire backend should be on the ally, only
# a thin front should be on the mac"). Until then the build copied engine/ into Resources and the
# app ran it, so an engine edit needed a rebuild; now an engine edit needs a DEPLOY to the machine
# the engine runs on, and this script builds the front alone.

# From a copy, for the same reason as smoke.sh: another chat pulling in this tree rewrites the files.
cp -R "$ROOT/macapp" "$TMP/src"
swiftc \
  "$TMP/src/Models.swift" \
  "$TMP/src/TierGuide.swift" \
  "$TMP/src/Store.swift" \
  "$TMP/src/Design.swift" \
  "$TMP/src/RemoveFilmSheet.swift" \
  "$TMP/src/AddFilmSheet.swift" \
  "$TMP/src/FilmPage.swift" \
  "$TMP/src/Pipeline.swift" \
  "$TMP/src/Catalog.swift" \
  "$TMP/src/VidAngelWeb.swift" \
  "$TMP/src/Settings.swift" \
  "$TMP/src/Views.swift" \
  "$TMP/src/main.swift" \
  -target "arm64-apple-macosx$MIN_MACOS" \
  -o "$BIN" -framework AppKit -framework SwiftUI -framework WebKit

# THE FILM'S PAGE IS DRAWN BEFORE THE APP IS ASSEMBLED (2026-12-27). A typecheck and a clean
# compile both passed on a view that aborted the app the first time it appeared; only drawing it
# shows that. smoke.sh compiles the same sources with the same flags and draws the page off screen.
MIN_MACOS="$MIN_MACOS" bash "$ROOT/macapp/smoke.sh" || { echo "refusing to build an app whose page cannot be drawn"; exit 1; }

mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
# The copy an older build left in the bundle goes: a file there is still an engine on this Mac.
rm -rf "${APP:?}/Contents/Resources/engine"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Expurgate</string>
  <key>CFBundleDisplayName</key><string>Expurgate</string>
  <key>CFBundleExecutable</key><string>Expurgate</string>
  <key>CFBundleIconFile</key><string>Expurgate</string>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>$MIN_MACOS</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict>
    <!-- 2026-12-26, the Ally move. The engine can live on another machine reached over plain
         HTTP on Tailscale (100.64.0.0/10), which ATS does not treat as a local range the way
         it treats loopback — with no exemption here the app refused to even open a socket to
         it, failing instantly with no connection while the identical request worked from
         command-line tools (which are not ATS-bound). The engine serves no secrets beyond
         LAN/Tailscale reach; arbitrary loads are the honest setting for a local app. -->
    <key>NSAllowsArbitraryLoads</key><true/>
  </dict>
</dict></plist>
PLIST

# The icon ships PRE-BUILT as .icns, the way Visionary's does. Compiling an asset catalogue needs
# actool, which needs full Xcode with an accepted licence — this machine has Xcode installed but
# xcode-select points at CommandLineTools and first-launch has never been run, and both of those
# need Adam's password. A checked-in .icns needs none of that.
if [ -f "$ROOT/macapp/Expurgate.icns" ]; then
  cp "$ROOT/macapp/Expurgate.icns" "$APP/Contents/Resources/Expurgate.icns"
fi
cp "$BIN" "$APP/Contents/MacOS/Expurgate"

# THE CERTIFICATE KEPT ITS OLD NAME. The rename to Expurgate (2026-09-24) changed this default to
# "Expurgate Local Signing", but the keychain only ever held "Discretion Local Signing" (what
# setup-signing-cert.sh creates) — so every build since quietly fell back to ad-hoc. Live-caught
# 2026-10-06: ad-hoc builds carrying a provenance tag were translocated by Gatekeeper and killed at
# launch ("Launch Constraint Violation", SIGKILL Code Signature Invalid) — the "failed to launch"
# Adam saw. Renaming the certificate would orphan every privacy grant tied to it, so the name stays.
IDENTITY="${SIGN_IDENTITY:-Discretion Local Signing}"
if codesign --force --deep -s "$IDENTITY" --timestamp=none "$APP"; then
  echo "signed with stable identity ($IDENTITY)"
elif [ -n "$ALLOW_ADHOC" ]; then
  echo "WARN: '$IDENTITY' unusable — ad-hoc because ALLOW_ADHOC is set; this build may not launch"
  codesign --force --deep -s - "$APP"
else
  # NOT a silent fallback any more: an ad-hoc bundle is the one that fails to launch, and a warning
  # line between "signed" and "built:" is exactly what a build check grepping for "built:" misses.
  echo "ERROR: could not sign with '$IDENTITY'. Run macapp/setup-signing-cert.sh (or set"
  echo "       SIGN_IDENTITY, or ALLOW_ADHOC=1 to build an ad-hoc bundle that may not launch)."
  exit 1
fi
codesign --verify --strict "$APP" || { echo "ERROR: signature does not verify"; exit 1; }
rm -rf "$TMP"
# The verification string deploy scripts grep for.
echo "built: $APP"
