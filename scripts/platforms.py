"""Platform registry for the 14-platform release wheel matrix.

Every wheel target has its own sealed pin file at the repository root
(``native-source.json`` for the default ``linux_x86_64`` target; otherwise
``native-source.<platform_tag>.json``). Each pin carries the provenance pins
shared by every platform (source commit, Cargo.lock digest, dependency
revisions, bundled native data, features) plus the platform record:

* ``platform``: the matrix cell id (the ``wheels-<platform>`` artifact suffix).
* ``platform_tag``: the platform tag the wheel is built with and recorded in
  its embedded ``build-info.json`` receipt (``linux_<arch>`` for glibc,
  ``linux_musl_<arch>`` for musl, ``macosx_11_0_universal2``, ``win_*``).
* ``wheel_platform_tags``: the explicit release platform tags the finished
  wheel must carry: the ``manylinux2014_<arch>`` / ``manylinux_2_17_<arch>``
  pair for the manylinux2014 cells, ``musllinux_1_2_<arch>`` for the musl
  cells, the build tag itself for macOS and Windows.
* ``library``: the cdylib file name the build produces and the wheel vendors.
* ``target`` / ``targets``: the Rust target triple(s) the native library is
  compiled for (``targets`` lists both slices of a macOS universal2 dylib).
* ``metadata_target`` (optional): the ``cargo metadata --filter-platform``
  triple when ``target`` is not a standard Cargo triple (macOS universal2,
  Alpine host triples).
* ``rustflags`` (optional): extra RUSTFLAGS the target's cdylib needs.
"""
from __future__ import annotations

import json
import platform
import sys
import sysconfig
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PIN_FILES = {
    "manylinux-x86_64": "native-source.json",
    "manylinux-i686": "native-source.linux_i686.json",
    "manylinux-aarch64": "native-source.linux_aarch64.json",
    "manylinux-armv7l": "native-source.linux_armv7l.json",
    "manylinux-ppc64le": "native-source.linux_ppc64le.json",
    "manylinux-s390x": "native-source.linux_s390x.json",
    "musllinux-x86_64": "native-source.linux_musl_x86_64.json",
    "musllinux-i686": "native-source.linux_musl_i686.json",
    "musllinux-aarch64": "native-source.linux_musl_aarch64.json",
    "musllinux-armv7l": "native-source.linux_musl_armv7l.json",
    "macos-universal": "native-source.macosx_11_0_universal2.json",
    "win-amd64": "native-source.win_amd64.json",
    "win-x86": "native-source.win32.json",
    "win-arm64": "native-source.win_arm64.json",
}

# Binary header checks: ELF (class, data encoding, e_machine), COFF/PE machine,
# Mach-O cputype.
_ELF = {
    "x86_64": (2, 1, 62),
    "i686": (1, 1, 3),
    "aarch64": (2, 1, 183),
    "armv7l": (1, 1, 40),
    "ppc64le": (2, 1, 21),
    "s390x": (2, 2, 22),
}
_PE = {"x86_64": 0x8664, "i686": 0x014C, "aarch64": 0xAA64}
_MACHO = {"x86_64": 0x01000007, "aarch64": 0x0100000C}
_TRIPLE_ARCH = {
    "x86_64-unknown-linux-gnu": "x86_64",
    "i686-unknown-linux-gnu": "i686",
    "aarch64-unknown-linux-gnu": "aarch64",
    "armv7-unknown-linux-gnueabihf": "armv7l",
    "powerpc64le-unknown-linux-gnu": "ppc64le",
    "s390x-unknown-linux-gnu": "s390x",
    "x86_64-unknown-linux-musl": "x86_64",
    "aarch64-unknown-linux-musl": "aarch64",
    "i586-alpine-linux-musl": "i686",
    "armv7-alpine-linux-musleabihf": "armv7l",
    "x86_64-pc-windows-msvc": "x86_64",
    "x86_64-pc-windows-gnu": "x86_64",
    "i686-pc-windows-msvc": "i686",
    "aarch64-pc-windows-msvc": "aarch64",
    "aarch64-apple-darwin": "aarch64",
    "x86_64-apple-darwin": "x86_64",
}


class Platform:
    def __init__(self, platform_id, pin_path, pins):
        self.id = platform_id
        self.pin_path = pin_path
        self.pins = pins

    @property
    def platform_tag(self):
        return self.pins["platform_tag"]

    @property
    def library(self):
        return self.pins["library"]

    @property
    def wheel_platform_tags(self):
        return self.pins["wheel_platform_tags"]

    @property
    def target(self):
        return self.pins["target"]


def _load(platform_id, filename):
    path = ROOT / filename
    return Platform(platform_id, path, json.loads(path.read_bytes()))


def all_platforms():
    return [_load(platform_id, filename) for platform_id, filename in PIN_FILES.items()]


def pin_for(identifier=None):
    """Resolve a matrix cell id, platform tag or pin file name to its sealed pin."""
    if identifier:
        if identifier in PIN_FILES:
            return _load(identifier, PIN_FILES[identifier])
        for platform_id, filename in PIN_FILES.items():
            if identifier == filename:
                return _load(platform_id, filename)
        matches = [platform for platform in all_platforms()
                   if platform.platform_tag == identifier]
        if len(matches) == 1:
            return matches[0]
        raise SystemExit(f"unknown platform {identifier!r} (expected one of {', '.join(PIN_FILES)})")
    platform_id, filename = _host_platform()
    return _load(platform_id, filename)


def is_musl_runtime():
    if "musl" in (sysconfig.get_config_var("HOST_GNU_TYPE") or ""):
        return True
    return any(Path("/lib").glob("ld-musl-*"))


def _host_platform():
    if sys.platform == "darwin":
        return "macos-universal", PIN_FILES["macos-universal"]
    if sys.platform == "win32":
        host = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        cells = {"win_amd64": "win-amd64", "win32": "win-x86", "win_arm64": "win-arm64"}
        if host not in cells:
            raise SystemExit(f"unsupported Windows host platform {host}")
        return cells[host], PIN_FILES[cells[host]]
    if sys.platform.startswith("linux"):
        arches = {"x86_64": "x86_64", "i686": "i686", "i386": "i686", "i586": "i686",
                  "aarch64": "aarch64", "arm64": "aarch64", "armv7l": "armv7l",
                  "armv8l": "armv7l", "ppc64le": "ppc64le", "s390x": "s390x"}
        arch = arches.get(platform.machine())
        if arch is None:
            raise SystemExit(f"unsupported Linux host architecture {platform.machine()!r}")
        family = "musllinux" if is_musl_runtime() else "manylinux"
        platform_id = f"{family}-{arch}"
        if platform_id not in PIN_FILES:
            raise SystemExit(f"unsupported Linux host platform {platform_id}")
        return platform_id, PIN_FILES[platform_id]
    raise SystemExit(f"unsupported host platform {sys.platform}")


# musl wheels link Rust std's unwinder against the system libgcc_s.so.1. The
# musllinux policy does not whitelist it (only libc.musl and libz), so the musl
# wheels carry the build environment's libgcc_s.so.1 next to libomml.so and the
# library finds it through an $ORIGIN rpath.
MUSL_BUNDLED_LIBRARIES = ("libgcc_s.so.1",)


def is_musl_pins(pins):
    targets = pins.get("targets") or [pins["target"]]
    return any("-musl" in target for target in targets)


def expected_bundled_libraries(pins):
    """The system libraries a wheel for this pin must bundle beside its cdylib."""
    return list(MUSL_BUNDLED_LIBRARIES) if is_musl_pins(pins) else []


def validate_bundled_libraries(pins, entries, directory):
    """Receipt bundled-library entries must be the pin's expected set, with matching
    files of the pinned architecture in the native staging directory."""
    if not isinstance(entries, list):
        raise ValueError("bundled_libraries must be a list")
    names = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise ValueError("invalid bundled_libraries entry")
        name = entry["name"]
        if Path(name).name != name or name in names:
            raise ValueError(f"invalid bundled library name: {name!r}")
        names.append(name)
        path = Path(directory) / name
        if not path.is_file():
            raise ValueError(f"bundled library is missing: {name}")
        if sha256(path.read_bytes()).hexdigest() != entry.get("sha256"):
            raise ValueError(f"bundled library differs from its receipt: {name}")
        verify_library(path, {**pins, "library": name})
    expected = expected_bundled_libraries(pins)
    if sorted(names) != sorted(expected):
        raise ValueError(f"bundled libraries {names} do not match the platform pin {expected}")


def _expected_archs(pins):
    targets = pins.get("targets") or [pins["target"]]
    archs = []
    for triple in targets:
        if triple not in _TRIPLE_ARCH:
            raise ValueError(f"unknown Rust target triple {triple!r}")
        arch = _TRIPLE_ARCH[triple]
        if arch not in archs:
            archs.append(arch)
    return archs


def _macho_cputypes(data):
    if len(data) < 8:
        raise ValueError("truncated Mach-O header")
    magic = int.from_bytes(data[:4], "big")
    if magic in (0xCAFEBABE, 0xCAFEBABF):
        count = int.from_bytes(data[4:8], "big")
        size = 20 if magic == 0xCAFEBABE else 32
        if len(data) < 8 + count * size:
            raise ValueError("truncated Mach-O fat header")
        return {int.from_bytes(data[8 + index * size:12 + index * size], "big")
                for index in range(count)}
    if magic in (0xFEEDFACF, 0xFEEDFACE):
        return {int.from_bytes(data[4:8], "little")}
    raise ValueError("not a Mach-O image")


def verify_library(path, pins):
    """The native library must be the binary format and architecture the pin targets."""
    data = Path(path).read_bytes()
    library = pins["library"]
    archs = _expected_archs(pins)
    if library.endswith(".so") or ".so." in library:
        if len(archs) != 1:
            raise ValueError(f"{library}: ELF targets need a single target triple")
        if data[:4] != b"\x7fELF":
            raise ValueError(f"{library} is not an ELF image")
        klass, encoding = data[4], data[5]
        machine = int.from_bytes(data[18:20], "big" if encoding == 2 else "little")
        want = _ELF[archs[0]]
        if (klass, encoding, machine) != want:
            raise ValueError(
                f"{library} ELF header does not match {archs[0]}: "
                f"class={klass} data={encoding} machine={machine}")
    elif library.endswith(".dll"):
        if len(archs) != 1:
            raise ValueError(f"{library}: PE targets need a single target triple")
        if data[:2] != b"MZ":
            raise ValueError(f"{library} is not a Windows PE image")
        offset = int.from_bytes(data[0x3C:0x40], "little")
        if data[offset:offset + 4] != b"PE\0\0":
            raise ValueError(f"{library} is not a Windows PE image")
        machine = int.from_bytes(data[offset + 4:offset + 6], "little")
        if machine != _PE[archs[0]]:
            raise ValueError(f"{library} PE machine {machine:#06x} does not match {archs[0]}")
    elif library.endswith(".dylib"):
        cputypes = _macho_cputypes(data)
        want = {_MACHO[arch] for arch in archs}
        if cputypes != want:
            raise ValueError(
                f"{library} Mach-O architectures {sorted(cputypes)} do not match {sorted(want)}")
    else:
        raise ValueError(f"unknown native library format: {library}")
