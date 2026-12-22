"""Summarise Sigstore bundles into a record of what was signed, by whom, where.

    python tools/signing_record.py dist/ --out signing-record.json

For every file in the directory that has a ``<file>.sigstore.json`` bundle
beside it, the record gives the file's sha256, the bundle's sha256, the Rekor
transparency-log index and integration time, the message digest the bundle
signs, and (when ``cryptography`` is installed, as it is wherever sigstore is)
the signer identity and OIDC issuer from the Fulcio certificate.

It checks one thing itself: that the digest inside each bundle equals the
file's sha256, so a bundle cannot be paired with the wrong file. It does
**not** verify the signature, the certificate chain or the log inclusion
proof; ``sigstore verify github`` does that, and CI runs it before this
(.github/workflows/ci.yml, job ``signed-artifacts``). A file without a bundle
is listed under ``unsigned`` and makes the exit status 1.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

BUNDLE_SUFFIX = ".sigstore.json"
# Fulcio's OIDC issuer extension (v2, DER UTF8String) and the legacy v1 one.
OID_ISSUER_V2 = "1.3.6.1.4.1.57264.1.8"
OID_ISSUER_V1 = "1.3.6.1.4.1.57264.1.1"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def certificate_identity(der: bytes) -> dict[str, str | None]:
    """Signer identity and issuer from a Fulcio certificate, if parseable here."""
    try:
        from cryptography import x509
    except ImportError:
        return {"identity": None, "issuer": None}
    cert = x509.load_der_x509_certificate(der)
    identity: str | None = None
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        uris = san.get_values_for_type(x509.UniformResourceIdentifier)
        emails = san.get_values_for_type(x509.RFC822Name)
        identity = (uris or emails or [None])[0]
    except x509.ExtensionNotFound:
        pass
    issuer: str | None = None
    for ext in cert.extensions:
        oid = ext.oid.dotted_string
        if oid in (OID_ISSUER_V2, OID_ISSUER_V1):
            raw = getattr(ext.value, "value", b"")
            if oid == OID_ISSUER_V2 and len(raw) > 2 and raw[0] == 0x0C:
                raw = raw[2:]  # strip the DER UTF8String tag and short length
            issuer = raw.decode("utf-8", "replace")
            if oid == OID_ISSUER_V2:
                break
    return {"identity": identity, "issuer": issuer}


def bundle_entry(path: Path, bundle_path: Path) -> dict[str, Any]:
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    material = bundle.get("verificationMaterial", {})
    tlog = (material.get("tlogEntries") or [{}])[0]
    signature = bundle.get("messageSignature", {})
    signed_digest = signature.get("messageDigest", {}).get("digest")
    signed_hex = base64.b64decode(signed_digest).hex() if signed_digest else None
    file_hex = sha256(path)
    entry: dict[str, Any] = {
        "file": path.name,
        "sha256": file_hex,
        "bundle": bundle_path.name,
        "bundle_sha256": sha256(bundle_path),
        "media_type": bundle.get("mediaType"),
        "signed_sha256": signed_hex,
        "digest_matches_file": signed_hex == file_hex,
        "rekor_log_index": int(tlog["logIndex"]) if "logIndex" in tlog else None,
        "rekor_integrated_time": (int(tlog["integratedTime"])
                                  if "integratedTime" in tlog else None),
    }
    raw = (material.get("certificate") or {}).get("rawBytes")
    if raw is None:
        chain = (material.get("x509CertificateChain") or {}).get("certificates") or []
        raw = chain[0].get("rawBytes") if chain else None
    entry.update(certificate_identity(base64.b64decode(raw)) if raw
                 else {"identity": None, "issuer": None})
    return entry


def record(directory: Path) -> dict[str, Any]:
    signed: list[dict[str, Any]] = []
    unsigned: list[str] = []
    for path in sorted(p for p in directory.iterdir() if p.is_file()):
        if path.name.endswith(BUNDLE_SUFFIX):
            continue
        bundle_path = path.with_name(path.name + BUNDLE_SUFFIX)
        if bundle_path.exists():
            signed.append(bundle_entry(path, bundle_path))
        else:
            unsigned.append(path.name)
    mismatched = [e["file"] for e in signed if not e["digest_matches_file"]]
    return {"signed": signed, "unsigned": unsigned, "digest_mismatches": mismatched,
            "passed": bool(signed) and not unsigned and not mismatched}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    result = record(args.directory)
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
