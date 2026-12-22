"""tools/signing_record.py pairs bundles with files and reads the signer.

The bundles here are synthetic: they have the shape of a Sigstore v0.3 bundle
but are not real signatures. The tool does not verify signatures (CI runs
``sigstore verify github`` for that); what is tested is the bookkeeping: the
digest check, the unsigned list and the certificate fields.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import signing_record  # noqa: E402

HAVE_CRYPTOGRAPHY = importlib.util.find_spec("cryptography") is not None
IDENTITY = ("https://github.com/example/repo/.github/workflows/ci.yml"
            "@refs/heads/main")
ISSUER = "https://token.actions.githubusercontent.com"


def _certificate_der() -> bytes:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID, ObjectIdentifier

    key = ec.generate_private_key(ec.SECP256R1())
    issuer_der = bytes([0x0C, len(ISSUER)]) + ISSUER.encode()
    now = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")]))
            .public_key(key.public_key())
            .serial_number(1)
            .not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(minutes=10))
            .add_extension(x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(IDENTITY)]), critical=True)
            .add_extension(x509.UnrecognizedExtension(
                ObjectIdentifier(signing_record.OID_ISSUER_V2), issuer_der), critical=False)
            .sign(key, hashes.SHA256()))
    return cert.public_bytes(serialization.Encoding.DER)


def _bundle(content: bytes, cert_der: bytes | None) -> dict[str, object]:
    material: dict[str, object] = {
        "tlogEntries": [{"logIndex": "123456", "integratedTime": "1766300000"}]}
    if cert_der is not None:
        material["certificate"] = {"rawBytes": base64.b64encode(cert_der).decode()}
    return {
        "mediaType": "application/vnd.dev.sigstore.bundle.v0.3+json",
        "verificationMaterial": material,
        "messageSignature": {"messageDigest": {
            "algorithm": "SHA2_256",
            "digest": base64.b64encode(hashlib.sha256(content).digest()).decode()},
            "signature": "AAAA"},
    }


class SigningRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _write(self, name: str, content: bytes, cert_der: bytes | None = None,
               bundle_for: bytes | None = None) -> None:
        (self.dir / name).write_bytes(content)
        bundle = _bundle(content if bundle_for is None else bundle_for, cert_der)
        (self.dir / (name + ".sigstore.json")).write_text(json.dumps(bundle))

    def test_every_file_signed_with_matching_digests_passes(self) -> None:
        self._write("a.whl", b"wheel")
        self._write("a.tar.gz", b"sdist")
        result = signing_record.record(self.dir)
        self.assertTrue(result["passed"])
        self.assertEqual([e["file"] for e in result["signed"]], ["a.tar.gz", "a.whl"])
        entry = result["signed"][1]
        self.assertEqual(entry["sha256"], hashlib.sha256(b"wheel").hexdigest())
        self.assertEqual(entry["rekor_log_index"], 123456)
        self.assertEqual(entry["rekor_integrated_time"], 1766300000)

    def test_a_file_without_a_bundle_fails(self) -> None:
        self._write("a.whl", b"wheel")
        (self.dir / "image.tar").write_bytes(b"image")
        result = signing_record.record(self.dir)
        self.assertFalse(result["passed"])
        self.assertEqual(result["unsigned"], ["image.tar"])
        self.assertEqual(signing_record.main([str(self.dir)]), 1)

    def test_a_bundle_for_other_bytes_is_a_mismatch(self) -> None:
        self._write("a.whl", b"tampered wheel", bundle_for=b"wheel")
        result = signing_record.record(self.dir)
        self.assertFalse(result["passed"])
        self.assertEqual(result["digest_mismatches"], ["a.whl"])

    def test_an_empty_directory_does_not_pass(self) -> None:
        self.assertFalse(signing_record.record(self.dir)["passed"])

    @unittest.skipUnless(HAVE_CRYPTOGRAPHY, "reading the certificate needs cryptography")
    def test_signer_identity_and_issuer_come_from_the_certificate(self) -> None:
        self._write("a.whl", b"wheel", cert_der=_certificate_der())
        entry = signing_record.record(self.dir)["signed"][0]
        self.assertEqual(entry["identity"], IDENTITY)
        self.assertEqual(entry["issuer"], ISSUER)


if __name__ == "__main__":
    unittest.main()
