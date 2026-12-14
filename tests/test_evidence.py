import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.verify_evidence import verify


class EvidenceTests(unittest.TestCase):
    def test_preserved_archive_and_corruption_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = b"fixture-only evidence\n"
            (root / "result.json").write_bytes(data)
            (root / "archive_sha256.json").write_text(json.dumps({"result.json": hashlib.sha256(data).hexdigest()}), encoding="utf-8")
            self.assertEqual(verify(root), 1)
            (root / "result.json").write_bytes(data + b"changed")
            with self.assertRaisesRegex(ValueError, "Hash mismatch"):
                verify(root)
            (root / "extra.txt").write_text("extra", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing or extra"):
                verify(root)
