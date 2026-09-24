#!/bin/bash
# One-time: create a STABLE self-signed code-signing identity in the login keychain.
#
# WHY IT MATTERS HERE. An ad-hoc signature (`codesign -s -`) ties macOS's privacy grants to the
# BINARY HASH, so every rebuild is a different app as far as TCC is concerned and every permission
# has to be granted again. Discretion reads the review proxies and writes to the scratch and state
# directories, and re-approving that after each build is how a tool stops being used. Signing with a
# fixed certificate ties the grants to the certificate instead, so they survive every rebuild.
#
# Ported from Visionary, which learned all three of the awkward flags the hard way. Same technique,
# different common name, because two apps sharing one identity would share their grants.
set -e
CN="${SIGN_IDENTITY:-Discretion Local Signing}"
KC="$HOME/Library/Keychains/login.keychain-db"
if security find-identity -p codesigning | grep -q "$CN"; then
  echo "identity already present: $CN"; exit 0
fi
WORK="$(mktemp -d)"
cat > "$WORK/ext.cnf" <<CNF
[req]
distinguished_name=dn
x509_extensions=v3
prompt=no
[dn]
CN=$CN
[v3]
basicConstraints=critical,CA:false
keyUsage=critical,digitalSignature
extendedKeyUsage=critical,codeSigning
CNF
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$WORK/k.pem" -out "$WORK/c.pem" \
  -days 7300 -config "$WORK/ext.cnf"
# -legacy: OpenSSL 3 writes a PKCS12 whose MAC Apple's `security` cannot read. It must be SHA1.
openssl pkcs12 -export -legacy -inkey "$WORK/k.pem" -in "$WORK/c.pem" -out "$WORK/id.p12" \
  -passout pass:x -name "$CN"
# -A: no per-app ACL, so codesign uses the key without putting up a keychain prompt on every build.
security import "$WORK/id.p12" -k "$KC" -P x -A -T /usr/bin/codesign
rm -rf "$WORK"
echo "created stable signing identity: $CN"
echo "rebuild with: bash macapp/build.sh"
