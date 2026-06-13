#!/usr/bin/env bash
# Generate the RS256 keypair used by the BFF to sign internal JWTs.
# Idempotent: refuses to overwrite an existing keypair (delete manually to rotate).

set -euo pipefail

KEYDIR="infra/secrets/bff-jwt"
mkdir -p "$KEYDIR"

if [[ -f "$KEYDIR/private.pem" || -f "$KEYDIR/public.pem" ]]; then
  echo "Keypair already exists at $KEYDIR — refusing to overwrite. Delete files manually to rotate." >&2
  exit 1
fi

# 2048-bit RSA — sufficient for a learning POC; spec says RS256.
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$KEYDIR/private.pem"
openssl rsa -in "$KEYDIR/private.pem" -pubout -out "$KEYDIR/public.pem"
chmod 600 "$KEYDIR/private.pem"

# Derive the JWK `kid` deterministically from the public key SHA-256 fingerprint.
KID=$(openssl rsa -in "$KEYDIR/private.pem" -pubout -outform DER 2>/dev/null \
      | openssl dgst -sha256 -binary | base64 | tr -d '=' | tr '/+' '_-' | cut -c1-16)
echo -n "$KID" > "$KEYDIR/kid"

echo "Generated BFF JWT keypair in $KEYDIR (kid=$KID)"
