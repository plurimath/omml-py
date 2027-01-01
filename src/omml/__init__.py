"""Thin transport over the canonical generated OMML Rust model library."""

from functools import lru_cache
import json

try:  # the wheel's PyO3 extension over the omml-rs engine
    from . import _native
except ImportError:  # pragma: no cover - a source checkout without a maturin build
    _native = None


class OMMLError(ValueError):
    def __init__(self, error):
        self.category = error["category"]
        self.contract = error.get("contract")
        self.detail = error
        super().__init__(error.get("message") or str(self.contract))


class NativeRuntimeError(RuntimeError):
    pass


def _extension():
    if _native is None:
        raise NativeRuntimeError(
            "the OMML native extension is missing; install a platform wheel or build with maturin"
        )
    return _native


class Runtime:
    """The compiled extension tier: the OMML engine rides in the wheel, so
    there is no external library to discover or load."""

    def __init__(self, library_path=None):
        if library_path is not None:
            raise NativeRuntimeError(
                "the OMML engine is compiled into the extension; an external library path is not supported"
            )
        if _extension().abi_version() != 1:
            raise NativeRuntimeError("Unsupported OMML ABI")

    def evaluate(self, xml, root="OMath"):
        if isinstance(xml, str):
            xml = xml.encode("utf-8")
        if not isinstance(xml, bytes) or not isinstance(root, str):
            raise TypeError("OMML input must be str or bytes; root must be str")
        reply = json.loads(_extension().roundtrip(root, xml))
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
