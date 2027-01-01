"""Repository-native CI: build the PyO3 extension wheel, install it in a fresh
environment, and run the installed tests.

Configuration lives in ci/native-source.json. The wheel is a PyO3 extension
(``omml._native``, abi3-py310) built by maturin from the omml-rs engine
revision pinned in native/Cargo.toml; every build checks that pin against the
``native.revision`` record here before invoking maturin.
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, venv, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "ci/native-source.json").read_text(encoding="utf-8"))
PACKAGE = CONFIG["package"]
NATIVE = CONFIG["native"]
EVIDENCE = ROOT / ".ci-evidence"
NATIVE_MANIFEST = ROOT / "native" / "Cargo.toml"
MATURIN = "maturin>=1.7,<2"
FORBIDDEN = ("libomml.so", "libomml.dylib", "omml.dll", "build-info.json")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(command, label, cwd=ROOT, env=None, timeout=3600):
    EVIDENCE.mkdir(exist_ok=True)
    start = time.monotonic()
    # Decode as UTF-8 explicitly: Windows consoles default to cp1252, and the
    # wheel builder's output carries UTF-8 (its built-wheel notice is not ASCII).
    result = subprocess.run([str(c) for c in command], cwd=cwd, env=env, text=True,
                            encoding="utf-8", errors="replace",
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    (EVIDENCE / f"{label}.log").write_text(result.stdout, encoding="utf-8")
    (EVIDENCE / f"{label}.json").write_text(json.dumps({
        "command": [str(c) for c in command], "exit_code": result.returncode,
        "seconds": round(time.monotonic() - start, 3)}, indent=2) + "\n", encoding="utf-8")
    if result.returncode:
        print(result.stdout[-6000:])
        raise SystemExit(f"{label} exited {result.returncode}; full output in .ci-evidence")
    return result.stdout


def check_native_pin():
    """native/Cargo.toml must pin the omml-rs engine revision and feature CI records."""
    text = NATIVE_MANIFEST.read_text(encoding="utf-8")
    dependency = re.search(r'^omml-rs\s*=\s*\{([^}]*)\}', text, re.M)
    if not dependency:
        raise SystemExit("native/Cargo.toml does not declare the omml-rs dependency")
    fields = dependency.group(1)
    revision = re.search(r'\brev\s*=\s*"([0-9a-f]{40})"', fields)
    features = re.search(r'\bfeatures\s*=\s*\[([^\]]*)\]', fields)
    if not revision or revision.group(1) != NATIVE["revision"]:
        raise SystemExit(
            "native/Cargo.toml pins omml-rs at "
            f"{revision.group(1) if revision else None}, ci/native-source.json records {NATIVE['revision']}")
    if not features or NATIVE["feature"] not in features.group(1):
        raise SystemExit(f"native/Cargo.toml lacks the {NATIVE['feature']} engine feature")
    lock = (NATIVE_MANIFEST.parent / "Cargo.lock").read_text(encoding="utf-8")
    if f"#{NATIVE['revision']}" not in lock:
        raise SystemExit("native/Cargo.lock does not lock the pinned omml-rs revision")
    return revision.group(1)


def build_python():
    """Isolated build environment carrying the maturin wheel builder."""
    env_dir = ROOT / ".ci-build-venv"
    python = env_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    maturin = env_dir / ("Scripts/maturin.exe" if sys.platform == "win32" else "bin/maturin")
    if not maturin.exists():
        venv.EnvBuilder(with_pip=True, clear=True, symlinks=sys.platform != "win32").create(env_dir)
        run([python, "-m", "pip", "install", "--quiet", MATURIN], "build-env")
    return maturin


def verify_wheel(wheel):
    """The wheel carries the compiled extension and no removed ctypes library."""
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        for name in names:
            if Path(name).name in FORBIDDEN:
                raise SystemExit(f"{wheel.name} carries the removed ctypes native library: {name}")
        if not any(name.startswith(f"{PACKAGE}/_native") for name in names):
            raise SystemExit(f"{wheel.name} lacks the compiled {PACKAGE}._native extension")
        source = archive.read(f"{PACKAGE}/__init__.py").decode("utf-8")
        if "ctypes" in source or "CDLL" in source or "OMML_NATIVE" in source:
            raise SystemExit(f"{wheel.name} still carries the ctypes runtime")


def build_wheel(dist):
    revision = check_native_pin()
    if dist.exists():
        shutil.rmtree(dist)
    dist.mkdir(parents=True, exist_ok=True)
    maturin = build_python()
    # maturin reads [tool.maturin] manifest-path = native/Cargo.toml from pyproject.toml
    # and compiles the engine into omml._native (abi3-py310) with the committed lock.
    run([maturin, "build", "--release", "--locked", "--out", dist], "wheel", timeout=7200)
    wheels = sorted(dist.glob(f"{PACKAGE}-*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected one wheel, found {[w.name for w in wheels]}")
    verify_wheel(wheels[0])
    (EVIDENCE / "wheel.json").write_text(json.dumps({
        "wheel": wheels[0].name, "sha256": digest(wheels[0]), "engine_revision": revision},
        indent=2) + "\n")


def environment():
    return ROOT / ".ci-venv"


def _install_dist_wheel():
    wheels = sorted((ROOT / "dist").glob("*.whl"))
    if len(wheels) != 1:
        raise SystemExit(f"expected one wheel, found {[w.name for w in wheels]}")
    if environment().exists():
        shutil.rmtree(environment())
    venv.EnvBuilder(with_pip=True, clear=True, symlinks=sys.platform != "win32").create(environment())
    python = environment() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    run([python, "-m", "pip", "install", "--no-index", wheels[0]], "install")


def install_wheel():
    build_wheel(ROOT / "dist")
    _install_dist_wheel()


def install_dist():
    dist = ROOT / "dist"
    if not any(dist.glob("*.whl")):
        raise SystemExit(f"no built wheel in {dist}")
    _install_dist_wheel()


def test_installed():
    blocked = {"PYTHONPATH", "PYTHONHOME", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH",
               "DYLD_FALLBACK_LIBRARY_PATH", "RUST_MIN_STACK"}
    clean = {key:value for key,value in os.environ.items()
             if key not in blocked and not key.startswith(("MML_", "OMML_", "PARSANOL_"))}
    if sys.platform == "win32":
        system = clean.get("SystemRoot", r"C:\Windows")
        clean["PATH"] = system + r"\System32;" + system
    python = environment() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    with tempfile.TemporaryDirectory(prefix=f"{PACKAGE}-installed-") as work:
        tests = Path(work) / "tests"
        if (ROOT / "tests").exists():
            shutil.copytree(ROOT / "tests", tests)
        location = run([python, "-c", f"import {PACKAGE}, pathlib; print(pathlib.Path({PACKAGE}.__file__).resolve())"],
                       "import-location", cwd=work, env=clean).strip()
        if Path(location).is_relative_to(ROOT / "src"):
            raise SystemExit(f"{PACKAGE} imported from the source tree, not the installed wheel: {location}")
        names = [Path(t).stem for t in CONFIG["tests"]]
        run([python, "-m", "unittest", "-v", *names], "test-installed", cwd=tests, env=clean)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("step", choices=("build-wheel", "install-wheel", "install-dist", "test-installed"))
    step = cli.parse_args().step
    {"build-wheel": lambda: build_wheel(ROOT / "dist"),
     "install-wheel": install_wheel,
     "install-dist": install_dist,
     "test-installed": test_installed}[step]()


if __name__ == "__main__":
    main()
