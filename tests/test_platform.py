from importlib.metadata import distribution
from pathlib import Path
import sys
import unittest

import omml
from omml import _native


class InstalledPlatform(unittest.TestCase):
    def test_extension_module_is_compiled_into_the_wheel(self):
        self.assertEqual(_native.abi_version(), 1)
        self.assertNotEqual(_native.engine_version(), "")
        location = Path(_native.__file__).resolve()
        self.assertTrue(location.is_relative_to(Path(omml.__file__).resolve().parent))
        self.assertFalse(location.name.startswith("libomml"))

    def test_wheel_is_an_abi3_platform_wheel(self):
        tags = {line.split(":", 1)[1].strip()
                for line in distribution("omml").read_text("WHEEL").splitlines()
                if line.startswith("Tag:")}
        self.assertTrue(tags)
        for tag in tags:
            self.assertRegex(tag, r"^cp310-abi3-")
            platform_tag = tag.rsplit("-", 1)[1]
            if sys.platform.startswith("linux"):
                self.assertNotRegex(platform_tag, r"^linux_")
                self.assertRegex(platform_tag, r"^(manylinux|musllinux)")
            elif sys.platform == "darwin":
                self.assertTrue(platform_tag.startswith("macosx_"))
            elif sys.platform == "win32":
                self.assertIn(platform_tag, ("win_amd64", "win32", "win_arm64"))
            else:
                self.fail(f"unexpected platform {sys.platform}")

    def test_wheel_carries_no_prebuilt_native_library_or_ctypes(self):
        names = {Path(str(entry)).name for entry in distribution("omml").files}
        for forbidden in ("libomml.so", "libomml.dylib", "omml.dll", "build-info.json"):
            self.assertNotIn(forbidden, names)
        source = Path(omml.__file__).read_text(encoding="utf-8")
        self.assertNotIn("ctypes", source)
        self.assertNotIn("CDLL", source)
        self.assertNotIn("OMML_NATIVE", source)


if __name__ == "__main__":
    unittest.main()
