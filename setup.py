from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sysconfig

from setuptools import Distribution, setup
from setuptools.command.build_py import build_py
from wheel.bdist_wheel import bdist_wheel


class NativeDistribution(Distribution):
    def has_ext_modules(self):
        return True


class NativeWheel(bdist_wheel):
    def get_tag(self):
        receipt = os.environ.get("OMML_NATIVE_RECEIPT")
        platform = None
        if receipt and Path(receipt).is_file():
            platform = json.loads(Path(receipt).read_bytes()).get("platform_tag")
        if not platform:
            platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
        return "py3", "none", platform


class BuildNative(build_py):
    def run(self):
        super().run()
        try:
            binary = Path(os.environ["OMML_NATIVE"])
            receipt = Path(os.environ["OMML_NATIVE_RECEIPT"])
        except KeyError as error:
            raise RuntimeError("Supply the pinned omml-rs library and its native receipt") from error
        info = json.loads(receipt.read_bytes())
        if binary.name != info["library"] or sha256(binary.read_bytes()).hexdigest() != info["sha256"]:
            raise RuntimeError("Native library disagrees with its receipt")
        platform = info.get("platform_tag")
        target = os.environ.get("OMML_WHEEL_PLATFORM")
        if not platform or (target is not None and platform != target):
            raise RuntimeError("Native library receipt targets another platform")
        native = Path(self.build_lib) / "omml" / "_native"
        native.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binary, native / binary.name)
        shutil.copyfile(receipt, native / "build-info.json")
        for entry in info.get("bundled_libraries", []):
            name = entry.get("name") if isinstance(entry, dict) else None
            if not isinstance(name, str) or Path(name).name != name:
                raise RuntimeError("Invalid bundled native library record")
            source = binary.parent / name
            if (not source.is_file()
                    or sha256(source.read_bytes()).hexdigest() != entry.get("sha256")):
                raise RuntimeError("Bundled native library disagrees with its receipt")
            shutil.copyfile(source, native / name)
        notices = receipt.parent / "licenses"
        if not notices.is_dir():
            raise RuntimeError("Native dependency licenses are required")
        shutil.copytree(notices, native / "licenses", dirs_exist_ok=True)


setup(distclass=NativeDistribution, cmdclass={"build_py": BuildNative, "bdist_wheel": NativeWheel})
