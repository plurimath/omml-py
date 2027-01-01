"""The extension module's transport queries and reply envelope contract."""
import json
from pathlib import Path
import unittest

import omml
from omml import _native as extension

NAMESPACE = "http://schemas.openxmlformats.org/officeDocument/2006/math"


class NativeExtensionTests(unittest.TestCase):
    def test_transport_queries(self):
        self.assertEqual(extension.abi_version(), 1)
        self.assertNotEqual(extension.engine_version(), "")

    def test_roundtrip_envelope_shape(self):
        xml = f'<m:oMath xmlns:m="{NAMESPACE}"><m:r><m:t>x</m:t></m:r></m:oMath>'.encode("utf-8")
        reply = json.loads(extension.roundtrip("OMath", xml))
        self.assertIs(reply["ok"], True)
        self.assertEqual(reply["abi_version"], 1)
        self.assertIsInstance(reply["result"]["model"], dict)
        self.assertIn("<m:oMath", reply["result"]["xml"])

    def test_roundtrip_refusal_envelopes_carry_the_category(self):
        contract = json.loads(extension.roundtrip("OMath", b"<broken>"))
        self.assertIs(contract["ok"], False)
        self.assertEqual(contract["error"]["category"], "contract")
        invalid = json.loads(extension.roundtrip("Unknown", b"<x/>"))
        self.assertIs(invalid["ok"], False)
        self.assertEqual(invalid["error"]["category"], "invalid_argument")

    def test_document_round_trip_and_python_surface(self):
        xml = f'<m:oMath xmlns:m="{NAMESPACE}"><m:r><m:t>x</m:t></m:r></m:oMath>'
        self.assertIn("<m:oMath", extension.round_trip(xml))
        self.assertIsNotNone(omml._native)

    def test_no_ctypes_runtime(self):
        source = Path(omml.__file__).read_text(encoding="utf-8")
        self.assertNotIn("ctypes", source)
        self.assertNotIn("CDLL", source)


if __name__ == "__main__":
    unittest.main()
