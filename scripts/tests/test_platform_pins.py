"""The 14-platform wheel matrix pin set: completeness, provenance agreement and binary checks."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import platforms
import wheel_tags

EXPECTED = {
    "manylinux-x86_64": ("linux_x86_64", {"manylinux2014_x86_64", "manylinux_2_17_x86_64"}, "libomml.so", "x86_64-unknown-linux-gnu"),
    "manylinux-i686": ("linux_i686", {"manylinux2014_i686", "manylinux_2_17_i686"}, "libomml.so", "i686-unknown-linux-gnu"),
    "manylinux-aarch64": ("linux_aarch64", {"manylinux2014_aarch64", "manylinux_2_17_aarch64"}, "libomml.so", "aarch64-unknown-linux-gnu"),
    "manylinux-armv7l": ("linux_armv7l", {"manylinux2014_armv7l", "manylinux_2_17_armv7l"}, "libomml.so", "armv7-unknown-linux-gnueabihf"),
    "manylinux-ppc64le": ("linux_ppc64le", {"manylinux2014_ppc64le", "manylinux_2_17_ppc64le"}, "libomml.so", "powerpc64le-unknown-linux-gnu"),
    "manylinux-s390x": ("linux_s390x", {"manylinux2014_s390x", "manylinux_2_17_s390x"}, "libomml.so", "s390x-unknown-linux-gnu"),
    "musllinux-x86_64": ("linux_musl_x86_64", {"musllinux_1_2_x86_64"}, "libomml.so", "x86_64-unknown-linux-musl"),
    "musllinux-i686": ("linux_musl_i686", {"musllinux_1_2_i686"}, "libomml.so", "i586-alpine-linux-musl"),
    "musllinux-aarch64": ("linux_musl_aarch64", {"musllinux_1_2_aarch64"}, "libomml.so", "aarch64-unknown-linux-musl"),
    "musllinux-armv7l": ("linux_musl_armv7l", {"musllinux_1_2_armv7l"}, "libomml.so", "armv7-alpine-linux-musleabihf"),
    "macos-universal": ("macosx_11_0_universal2", {"macosx_11_0_universal2"}, "libomml.dylib", "universal2-apple-darwin"),
    "win-amd64": ("win_amd64", {"win_amd64"}, "omml.dll", "x86_64-pc-windows-msvc"),
    "win-x86": ("win32", {"win32"}, "omml.dll", "i686-pc-windows-msvc"),
    "win-arm64": ("win_arm64", {"win_arm64"}, "omml.dll", "aarch64-pc-windows-msvc"),
}

SHARED = ("native_source_commit", "cargo_lock_sha256", "native_source_dependencies", "native_data",
          "features", "chrono_archive", "ruby_oracle_fixture_sha256", "model_count", "binary_policy")


def elf_header(arch):
    klass, encoding, machine = platforms._ELF[arch]
    header = bytearray(64)
    header[0:4] = b"\x7fELF"
    header[4] = klass
    header[5] = encoding
    header[18:20] = machine.to_bytes(2, "big" if encoding == 2 else "little")
    return bytes(header)


def pe_header(machine):
    header = bytearray(0x80)
    header[0:2] = b"MZ"
    header[0x3C:0x40] = (0x40).to_bytes(4, "little")
    header[0x40:0x44] = b"PE\0\0"
    header[0x44:0x46] = machine.to_bytes(2, "little")
    return bytes(header)


def fat_macho(cputypes):
    header = bytearray(8)
    header[0:4] = (0xCAFEBABE).to_bytes(4, "big")
    header[4:8] = len(cputypes).to_bytes(4, "big")
    for cputype in cputypes:
        entry = bytearray(20)
        entry[0:4] = cputype.to_bytes(4, "big")
        header += entry
    return bytes(header)


class PinSetTests(unittest.TestCase):
    def pins(self):
        return {platform.id: platform for platform in platforms.all_platforms()}

    def test_fourteen_platform_cells_are_pinned(self):
        self.assertEqual(set(platforms.PIN_FILES), set(EXPECTED))
        self.assertEqual(len(EXPECTED), 14)
        pins = self.pins()
        seen_tags = set()
        for platform_id, (tag, wheel_tags, library, target) in EXPECTED.items():
            with self.subTest(platform=platform_id):
                platform = pins[platform_id]
                self.assertEqual(platform.pins["platform"], platform_id)
                self.assertEqual(platform.platform_tag, tag)
                self.assertEqual(set(platform.wheel_platform_tags), wheel_tags)
                self.assertEqual(platform.library, library)
                self.assertEqual(platform.target, target)
                self.assertEqual(platform.pin_path.name,
                                 "native-source.json" if tag == "linux_x86_64" else f"native-source.{tag}.json")
                self.assertEqual(len(platform.wheel_platform_tags), len(wheel_tags))
                seen_tags.update(platform.wheel_platform_tags)
        self.assertEqual(len(seen_tags), 20)  # 14 wheels, six dual manylinux tag pairs

    def test_pins_agree_on_shared_provenance(self):
        pins = self.pins()
        reference = pins["manylinux-x86_64"].pins
        for platform_id, platform in pins.items():
            for key in SHARED:
                with self.subTest(platform=platform_id, key=key):
                    self.assertEqual(platform.pins[key], reference[key])
        config = json.loads((platforms.ROOT / "ci/native-source.json").read_bytes())
        native = config["native"]
        self.assertEqual(native["revision"], reference["native_source_commit"])
        self.assertEqual(native["deps"]["lutaml_rs"]["revision"],
                         reference["native_source_dependencies"]["lutaml-rs"])
        self.assertTrue(all(native["library_stem"] in platform.library for platform in pins.values()))

    def test_wheel_platform_tags_require_measured_policy(self):
        for platform_id, (tag, wheel_tags, library, target) in EXPECTED.items():
            with self.subTest(platform=platform_id):
                policies = [item for item in wheel_tags if item.startswith(("manylinux_2_", "musllinux_"))]
                if tag.startswith("linux_"):
                    self.assertEqual(len(policies), 1)
                    self.assertRegex(policies[0], r"^(?:manylinux_2_17|musllinux_1_2)_")
                    glibc = not tag.startswith("linux_musl_")
                    self.assertEqual(any(item.startswith("manylinux2014_") for item in wheel_tags), glibc)
                else:
                    self.assertEqual(wheel_tags, {tag})

    def test_target_triples_and_binary_formats(self):
        pins = self.pins()
        macos = pins["macos-universal"].pins
        self.assertEqual(macos["targets"], ["aarch64-apple-darwin", "x86_64-apple-darwin"])
        self.assertEqual(macos["metadata_target"], "aarch64-apple-darwin")
        for platform_id, platform in pins.items():
            if platform_id != "macos-universal":
                self.assertIn(platform.target, platforms._TRIPLE_ARCH, platform_id)
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            def check(platform_id, content):
                pin = pins[platform_id].pins
                path = root / pin["library"]
                path.write_bytes(content)
                platforms.verify_library(path, pin)
            check("manylinux-x86_64", elf_header("x86_64"))
            check("manylinux-i686", elf_header("i686"))
            check("manylinux-aarch64", elf_header("aarch64"))
            check("manylinux-armv7l", elf_header("armv7l"))
            check("manylinux-ppc64le", elf_header("ppc64le"))
            check("manylinux-s390x", elf_header("s390x"))
            check("musllinux-armv7l", elf_header("armv7l"))
            check("win-amd64", pe_header(0x8664))
            check("win-x86", pe_header(0x014C))
            check("win-arm64", pe_header(0xAA64))
            check("macos-universal", fat_macho([0x0100000C, 0x01000007]))
            with self.assertRaises(ValueError):
                check("manylinux-x86_64", elf_header("aarch64"))
            with self.assertRaises(ValueError):
                check("win-x86", pe_header(0x8664))
            with self.assertRaises(ValueError):
                check("macos-universal", fat_macho([0x01000007]))

    def test_release_tags_for_measured_policy(self):
        self.assertEqual(wheel_tags.release_tags("manylinux_2_17_ppc64le"),
                         ["manylinux2014_ppc64le", "manylinux_2_17_ppc64le"])
        self.assertEqual(wheel_tags.release_tags("manylinux_2_17_x86_64"),
                         ["manylinux2014_x86_64", "manylinux_2_17_x86_64"])
        self.assertEqual(wheel_tags.release_tags("musllinux_1_2_x86_64"), ["musllinux_1_2_x86_64"])
        with self.assertRaises(SystemExit):
            wheel_tags.release_tags("manylinux_2_28_x86_64")
        with self.assertRaises(SystemExit):
            wheel_tags.release_tags("linux_x86_64")
        for platform_id, (tag, tags, library, target) in EXPECTED.items():
            with self.subTest(platform=platform_id):
                policy = wheel_tags.required_policy(tags)
                if tag.startswith("linux_"):
                    arch = tag.replace("linux_musl_", "").replace("linux_", "")
                    prefix = "musllinux_1_2_" if tag.startswith("linux_musl_") else "manylinux_2_17_"
                    self.assertEqual(policy, prefix + arch)
                    self.assertEqual(set(wheel_tags.release_tags(policy)), tags)
                else:
                    self.assertIsNone(policy)
        with self.assertRaises(SystemExit):
            wheel_tags.required_policy({"manylinux_2_28_x86_64"})

    def test_measured_policy_must_fit_release_policy(self):
        self.assertTrue(wheel_tags.policy_satisfies("manylinux_2_17_i686", "manylinux_2_17_i686"))
        self.assertTrue(wheel_tags.policy_satisfies("manylinux_2_5_i686", "manylinux_2_17_i686"))
        self.assertTrue(wheel_tags.policy_satisfies("musllinux_1_1_x86_64", "musllinux_1_2_x86_64"))
        self.assertFalse(wheel_tags.policy_satisfies("manylinux_2_28_x86_64", "manylinux_2_17_x86_64"))
        self.assertFalse(wheel_tags.policy_satisfies("manylinux_2_17_aarch64", "manylinux_2_17_x86_64"))
        self.assertFalse(wheel_tags.policy_satisfies("musllinux_1_2_x86_64", "manylinux_2_17_x86_64"))
        self.assertFalse(wheel_tags.policy_satisfies("linux_i686", "manylinux_2_17_i686"))

    def test_musl_pins_carry_libgcc_rpath_and_bundle(self):
        pins = self.pins()
        for platform_id, platform in pins.items():
            with self.subTest(platform=platform_id):
                flags = platform.pins.get("rustflags") or ""
                if platform.platform_tag.startswith("linux_musl_"):
                    self.assertIn("-C link-arg=-Wl,-rpath,$ORIGIN", flags)
                    self.assertEqual(platforms.expected_bundled_libraries(platform.pins), ["libgcc_s.so.1"])
                    if platform_id in ("musllinux-x86_64", "musllinux-aarch64"):
                        self.assertIn("-C target-feature=-crt-static", flags)
                else:
                    self.assertEqual(platforms.expected_bundled_libraries(platform.pins), [])

    def test_bundled_libraries_are_validated_against_the_pin(self):
        import hashlib
        pin = platforms.pin_for("musllinux-x86_64").pins
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            header = elf_header("x86_64")
            (root / "libgcc_s.so.1").write_bytes(header)
            entry = {"name": "libgcc_s.so.1",
                     "sha256": hashlib.sha256(header).hexdigest(), "source": "/usr/lib/libgcc_s.so.1"}
            platforms.validate_bundled_libraries(pin, [entry], root)
            with self.assertRaises(ValueError):
                platforms.validate_bundled_libraries(pin, [{**entry, "sha256": "0" * 64}], root)
            with self.assertRaises(ValueError):
                platforms.validate_bundled_libraries(pin, [], root)
            with self.assertRaises(ValueError):
                platforms.validate_bundled_libraries(pin, [{**entry, "name": "../libgcc_s.so.1"}], root)
            (root / "libgcc_s.so.1").write_bytes(elf_header("aarch64"))
            with self.assertRaises(ValueError):
                platforms.validate_bundled_libraries(pin, [entry], root)
        glibc = platforms.pin_for("manylinux-x86_64").pins
        with tempfile.TemporaryDirectory() as work:
            (Path(work) / "libgcc_s.so.1").write_bytes(elf_header("x86_64"))
            with self.assertRaises(ValueError):
                platforms.validate_bundled_libraries(glibc, [entry], work)

    def test_pin_lookup_accepts_ids_tags_and_files(self):
        self.assertEqual(platforms.pin_for("manylinux-ppc64le").platform_tag, "linux_ppc64le")
        self.assertEqual(platforms.pin_for("linux_musl_aarch64").id, "musllinux-aarch64")
        self.assertEqual(platforms.pin_for("native-source.win32.json").id, "win-x86")
        self.assertEqual(platforms.pin_for("win_arm64").id, "win-arm64")
        with self.assertRaises(SystemExit):
            platforms.pin_for("linux_sparc64")


if __name__ == "__main__":
    unittest.main()
