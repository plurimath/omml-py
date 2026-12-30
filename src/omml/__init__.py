"""Thin transport over the canonical generated OMML Rust model library."""

from ctypes import CDLL, c_char_p, c_size_t, c_uint32, c_void_p, string_at
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import platform as _platform
import sys
import sysconfig


def _runtime_platform():
    return sysconfig.get_platform().replace("-", "_").replace(".", "_")


def _musl_runtime():
    if "musl" in (sysconfig.get_config_var("HOST_GNU_TYPE") or ""):
        return True
    return any(Path("/lib").glob("ld-musl-*"))


def _expected_library(platform_tag):
    if not isinstance(platform_tag, str):
        return None
    if platform_tag == "win32" or platform_tag.startswith("win_"):
        return "omml.dll"
    if platform_tag.startswith("macosx_"):
        return "libomml.dylib"
    if platform_tag.startswith("linux_"):
        return "libomml.so"
    return None


def _platform_compatible(platform_tag):
    """Whether the bundled native library's receipt targets this interpreter's platform."""
    if not isinstance(platform_tag, str):
        return False
    if platform_tag.startswith("linux_musl_"):
        arch = platform_tag[len("linux_musl_"):]
        return (sys.platform.startswith("linux") and _runtime_platform() == f"linux_{arch}"
                and _musl_runtime())
    if platform_tag.startswith("linux_"):
        return (sys.platform.startswith("linux") and _runtime_platform() == platform_tag
                and not _musl_runtime())
    if platform_tag == "macosx_11_0_universal2":
        if sys.platform != "darwin" or _platform.machine() not in ("arm64", "x86_64"):
            return False
        try:
            major = int(_platform.mac_ver()[0].split(".")[0])
        except ValueError:
            return False
        return major >= 11
    if platform_tag in ("win_amd64", "win32", "win_arm64"):
        return _runtime_platform() == platform_tag
    return False


class OMMLError(ValueError):
    def __init__(self, error):
        self.category = error["category"]
        self.contract = error.get("contract")
        self.detail = error
        super().__init__(error.get("message") or str(self.contract))


class NativeRuntimeError(RuntimeError):
    pass


class Runtime:
    def __init__(self, library_path=None):
        if library_path is None:
            directory = Path(__file__).with_name("_native")
            receipt = json.loads((directory / "build-info.json").read_bytes())
            platform_tag = receipt.get("platform_tag")
            if (receipt["abi_version"] != 1
                    or receipt.get("library") != _expected_library(platform_tag)
                    or not _platform_compatible(platform_tag)):
                raise NativeRuntimeError("Unsupported bundled OMML ABI")
            library_path = directory / receipt["library"]
            if sha256(library_path.read_bytes()).hexdigest() != receipt["sha256"]:
                raise NativeRuntimeError("Bundled OMML library digest mismatch")
            for entry in receipt.get("bundled_libraries", ()):
                name = entry.get("name") if isinstance(entry, dict) else None
                if not isinstance(name, str) or Path(name).name != name:
                    raise NativeRuntimeError("Invalid bundled OMML library record")
                bundled = directory / name
                if (not bundled.is_file()
                        or sha256(bundled.read_bytes()).hexdigest() != entry.get("sha256")):
                    raise NativeRuntimeError("Bundled OMML library digest mismatch")
        self._library = CDLL(str(library_path))
        library = self._library
        library.omml_abi_version.argtypes = []
        library.omml_abi_version.restype = c_uint32
        if library.omml_abi_version() != 1:
            raise NativeRuntimeError("Unsupported OMML ABI")
        library.omml_roundtrip_json_v1.argtypes = [c_char_p, c_size_t, c_char_p, c_size_t]
        library.omml_roundtrip_json_v1.restype = c_void_p
        library.omml_free_json_v1.argtypes = [c_void_p]
        library.omml_free_json_v1.restype = None

    def evaluate(self, xml, root="OMath"):
        if isinstance(xml, str):
            xml = xml.encode("utf-8")
        if not isinstance(xml, bytes) or not isinstance(root, str):
            raise TypeError("OMML input must be str or bytes; root must be str")
        root_bytes = root.encode("utf-8")
        pointer = self._library.omml_roundtrip_json_v1(root_bytes, len(root_bytes), xml, len(xml))
        if not pointer:
            raise NativeRuntimeError("OMML native ABI returned a null result")
        try:
            reply = json.loads(string_at(pointer))
        finally:
            self._library.omml_free_json_v1(pointer)
        if not isinstance(reply, dict) or reply.get("abi_version") != 1:
            raise NativeRuntimeError("Invalid OMML native ABI envelope")
        if reply.get("ok") is False and isinstance(reply.get("error"), dict):
            raise OMMLError(reply["error"])
        if reply.get("ok") is not True or not isinstance(reply.get("result"), dict):
            raise NativeRuntimeError("Invalid OMML native result")
        return reply["result"]


@lru_cache(maxsize=1)
def _runtime():
    return Runtime()


def parse(xml, root="OMath"):
    """Return the Rust generated model's official serialized JSON object."""
    return _runtime().evaluate(xml, root)["model"]


def roundtrip(xml, root="OMath"):
    """Parse and serialize XML through the Rust generated OMML model."""
    return _runtime().evaluate(xml, root)["xml"]
