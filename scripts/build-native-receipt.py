"""Build the pinned native library from a clean pinned checkout and write a build receipt.

The receipt records what CI actually built: source commit, Cargo.lock hash, target and
platform, compiler and Cargo versions, the exact build invocation, the resulting
library hash, and any system library the wheel bundles beside the cdylib (musl
wheels bundle the build environment's libgcc_s.so.1). The platform record (target
triple(s), platform tag, library name, feature set, optional RUSTFLAGS and metadata
filter platform) comes from the sealed platform pin file (--pins). Cross targets
compile with `cargo build --target <triple>`;
multi-target pins (macOS universal2) build each slice and combine them with `lipo`.
scripts/build-wheel.py --build-receipt validates this receipt against the repository
pins and the actual binary before packing. It does not replace the pinned
library_sha256 path for historical source pins; current public pins require a build
receipt.
"""

import argparse
from hashlib import sha256
import glob
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys

import platforms

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def find_libgcc():
    """The libgcc_s.so.1 the musl toolchain linked the cdylib against."""
    candidates = []
    for compiler in ("cc", "gcc"):
        path = shutil.which(compiler)
        if not path:
            continue
        result = subprocess.run([path, "-print-file-name=libgcc_s.so.1"],
                                capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            candidates.append(Path(result.stdout.strip()))
    for pattern in ("/usr/lib*/libgcc_s.so.1", "/usr/lib/gcc/*/*/libgcc_s.so.1",
                    "/usr/lib/*/libgcc_s.so.1", "/lib*/libgcc_s.so.1"):
        candidates.extend(Path(match) for match in sorted(glob.glob(pattern)))
    for candidate in candidates:
        if candidate.is_absolute() and candidate.is_file():
            return candidate.resolve()
    raise SystemExit("refusing to build: libgcc_s.so.1 was not found in the musl build environment")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--rust-source", required=True, type=Path)
    cli.add_argument("--target-dir", required=True, type=Path)
    cli.add_argument("--out-dir", required=True, type=Path)
    cli.add_argument("--pins", type=Path, default=ROOT / "native-source.json")
    args = cli.parse_args()
    source = args.rust_source.resolve()
    pins = json.loads(args.pins.read_bytes())
    library_name = pins["library"]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if revision != pins["native_source_commit"]:
        raise SystemExit(f"refusing to build: checkout is {revision}, pinned {pins['native_source_commit']}")
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=source):
        raise SystemExit("refusing to build: native checkout is not clean")
    lock = digest(source / "Cargo.lock")
    if lock != pins["cargo_lock_sha256"]:
        raise SystemExit(f"refusing to build: Cargo.lock {lock} differs from pinned {pins['cargo_lock_sha256']}")
    rustc = subprocess.check_output(["rustc", "-vV"], text=True)
    host = next(line.removeprefix("host: ") for line in rustc.splitlines() if line.startswith("host: "))
    cargo = subprocess.check_output(["cargo", "-V"], text=True).strip()
    targets = pins.get("targets") or [pins["target"]]
    target = args.target_dir.resolve()
    env = dict(os.environ, CARGO_TARGET_DIR=str(target))
    # Cross images preset CARGO_BUILD_TARGET; the invocation names --target explicitly.
    env.pop("CARGO_BUILD_TARGET", None)
    if pins.get("rustflags"):
        env["RUSTFLAGS"] = (env.get("RUSTFLAGS", "") + " " + pins["rustflags"]).strip()
    invocations = []
    slices = []
    for triple in targets:
        invocation = ["cargo", "build", "--locked", "--release", "--lib"]
        for feature in pins.get("features", []):
            invocation += ["--features", feature]
        if triple == host:
            built = target / "release" / library_name
        else:
            if not shutil.which("rustup"):
                raise SystemExit(
                    f"refusing to build: target {triple} differs from host {host} and rustup is unavailable")
            subprocess.run(["rustup", "target", "add", triple], check=True)
            invocation += ["--target", triple]
            built = target / triple / "release" / library_name
        subprocess.run(invocation, cwd=source, env=env, check=True)
        if not built.is_file():
            raise SystemExit(f"cargo did not produce {library_name} for {triple}")
        slices.append(built)
        invocations.append(invocation)
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    library = out / library_name
    if len(slices) == 1:
        shutil.copy2(slices[0], library)
    else:
        if not all(triple.endswith("-apple-darwin") for triple in targets) or not shutil.which("lipo"):
            raise SystemExit("multi-target builds are only supported as lipo-built macOS universal dylibs")
        subprocess.run(["lipo", "-create", *[str(point) for point in slices],
                        "-output", str(library)], check=True)
    try:
        platforms.verify_library(library, pins)
    except ValueError as error:
        raise SystemExit(f"refusing to emit native library: {error}")
    bundled_libraries = []
    for name in platforms.expected_bundled_libraries(pins):
        if name != "libgcc_s.so.1":
            raise SystemExit(f"refusing to build: no finder for bundled library {name}")
        source_libgcc = find_libgcc()
        destination = out / name
        shutil.copyfile(source_libgcc, destination)
        bundled_libraries.append({
            "name": name, "sha256": digest(destination), "source": str(source_libgcc)})
    try:
        platforms.validate_bundled_libraries(pins, bundled_libraries, out)
    except ValueError as error:
        raise SystemExit(f"refusing to emit bundled native library: {error}")
    metadata = out / "cargo-metadata.json"
    metadata_target = pins.get("metadata_target") or pins["target"]
    metadata_command = ["cargo", "metadata", "--locked", "--format-version", "1",
                        "--filter-platform", metadata_target]
    for feature in pins.get("features", []):
        metadata_command += ["--features", feature]
    metadata.write_bytes(subprocess.check_output(metadata_command, cwd=source, env=env))
    receipt = {
        "kind": "native-build-receipt/v1",
        "build_host": {"system": platform.system(), "release": platform.release(),
                       "version": platform.version(), "machine": platform.machine(), "python": sys.version},
        "native_source_commit": revision,
        "cargo_lock_sha256": lock,
        "platform_tag": pins["platform_tag"],
        "target": pins["target"],
        "targets": targets,
        "metadata_target": metadata_target,
        "rustflags": pins.get("rustflags"),
        "rustc": rustc.strip().splitlines()[0],
        "rustc_verbose": rustc.strip(),
        "cargo": cargo,
        "invocation": invocations[0] if len(invocations) == 1 else invocations,
        "metadata_invocation": metadata_command,
        "profile": "release",
        "library": library_name,
        "library_sha256": digest(library),
        "bundled_libraries": bundled_libraries,
        "slices": [{"target": triple, "sha256": digest(point)}
                   for triple, point in zip(targets, slices)],
        "cargo_metadata_sha256": digest(metadata),
    }
    (out / "build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({k: receipt[k] for k in ("native_source_commit", "platform_tag", "library", "library_sha256")}))


if __name__ == "__main__":
    sys.exit(main())
