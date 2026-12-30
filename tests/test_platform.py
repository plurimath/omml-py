import hashlib
from importlib.metadata import distribution
import json
from pathlib import Path
import platform
import sys
import sysconfig
import unittest

import omml


class InstalledPlatform(unittest.TestCase):
    def test_expected_library_names(self):
        self.assertEqual(omml._expected_library("win32"), "omml.dll")
        self.assertEqual(omml._expected_library("win_amd64"), "omml.dll")
        self.assertEqual(omml._expected_library("win_arm64"), "omml.dll")
        self.assertEqual(omml._expected_library("linux_musl_x86_64"), "libomml.so")
        self.assertEqual(omml._expected_library("linux_x86_64"), "libomml.so")
        self.assertEqual(omml._expected_library("macosx_11_0_universal2"), "libomml.dylib")
        self.assertIsNone(omml._expected_library("bogus_platform"))
        self.assertIsNone(omml._expected_library(None))

    def test_bundled_native_matches_installed_wheel_platform(self):
        omml.Runtime()
        native = Path(omml.__file__).with_name("_native")
        receipt = json.loads((native / "build-info.json").read_bytes())
        platform_tag = receipt["platform_tag"]
        runtime = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        if platform_tag.startswith("linux_musl_"):
            arch = platform_tag[len("linux_musl_"):]
            self.assertEqual(sysconfig.get_platform(), f"linux-{arch}")
            self.assertTrue(any(Path("/lib").glob("ld-musl-*"))
                            or "musl" in (sysconfig.get_config_var("HOST_GNU_TYPE") or ""))
            expected_library = "libomml.so"
            expected_tags = {f"py3-none-musllinux_1_2_{arch}"}
        elif platform_tag.startswith("linux_"):
            arch = platform_tag[len("linux_"):]
            self.assertEqual(sysconfig.get_platform(), f"linux-{arch}")
            self.assertFalse(any(Path("/lib").glob("ld-musl-*")))
            expected_library = "libomml.so"
            expected_tags = {f"py3-none-manylinux2014_{arch}", f"py3-none-manylinux_2_17_{arch}"}
        elif platform_tag == "macosx_11_0_universal2":
            self.assertEqual(sys.platform, "darwin")
            self.assertIn(platform.machine(), ("arm64", "x86_64"))
            expected_library = "libomml.dylib"
            expected_tags = {"py3-none-macosx_11_0_universal2"}
        elif platform_tag in ("win_amd64", "win32", "win_arm64"):
            self.assertEqual(runtime, platform_tag)
            expected_library = "omml.dll"
            expected_tags = {f"py3-none-{platform_tag}"}
        else:
            self.fail(f"unexpected bundled platform tag {platform_tag!r}")
        self.assertEqual(receipt["library"], expected_library)
        self.assertEqual(hashlib.sha256((native / expected_library).read_bytes()).hexdigest(), receipt["sha256"])
        bundled = receipt.get("bundled_libraries")
        self.assertIsInstance(bundled, list)
        if platform_tag.startswith("linux_musl_"):
            self.assertEqual([entry["name"] for entry in bundled], ["libgcc_s.so.1"])
        else:
            self.assertEqual(bundled, [])
        for entry in bundled:
            self.assertEqual(
                hashlib.sha256((native / entry["name"]).read_bytes()).hexdigest(),
                entry["sha256"])
        tags = {line.split(":", 1)[1].strip()
                for line in distribution("omml").read_text("WHEEL").splitlines()
                if line.startswith("Tag:")}
        self.assertEqual(tags, expected_tags)
        manifest = json.loads((native / "licenses" / "manifest.json").read_bytes())
        for dependency in manifest:
            for name, digest in dependency["notices"].items():
                self.assertEqual(hashlib.sha256((native / "licenses" / name).read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
