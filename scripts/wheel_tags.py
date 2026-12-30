#!/usr/bin/env python3
"""Give every release wheel its explicit platform tag, then check every wheel.

setuptools tags the wheel `py3-none-<platform_tag>` from its build receipt: the
pre-auditwheel tags are `linux_<arch>` (glibc) or `linux_musl_<arch>` (musl), and
`macosx_11_0_universal2` / `win_*` for the host platforms. These wheels ship a
ctypes-loaded native library, so their real Linux compatibility is set by the
glibc/musl version that library needs. `auditwheel show` measures it; the measured
policy must fit the policy the platform pin requires: same libc family and
architecture, and no newer glibc/musl requirement (`manylinux_2_17_<arch>` for the
manylinux2014 cells, `musllinux_1_2_<arch>` for the musllinux cells; a 32-bit
manylinux library may measure only `manylinux_2_5_<arch>` symbols). The wheel is then
retagged to the explicit release platform tags from the pin: the dual
`manylinux2014_<arch>` / `manylinux_2_17_<arch>` tag pair, or `musllinux_1_2_<arch>`.
A wheel still carrying a `linux_*` tag, or any platform tag outside the release
matrix, fails here instead of at upload time.

After that, every wheel goes through `twine check`, and its file name and
WHEEL tags are printed and saved to .ci-evidence/wheel-tags.json.

Usage: python scripts/wheel_tags.py DIST_DIR [--pins PIN_FILE | --platform PLATFORM]
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
import venv
import zipfile
from pathlib import Path

import platforms

TOOLS = ["auditwheel==6.8.2", "wheel==0.48.0"]
TWINE = "twine==7.0.0"
# twine's keyring dependency on Linux pulls SecretStorage -> cryptography, which has
# no wheels for the 32-bit Linux cells; twine's auth treats keyring as optional.
TWINE_DEPENDENCIES = [
    "id",
    "packaging>=26.1",
    "readme-renderer>=35.0",
    "requests>=2.20",
    "requests-toolbelt!=0.9.0,>=0.8.0",
    "rfc3986>=1.4.0",
    "rich>=14.3.3",
    "urllib3>=1.26.0",
]
POLICY = re.compile(r"(?:many|musl)linux_\d+_\d+_[a-z0-9_]+")
POLICY_PARTS = re.compile(r"(manylinux|musllinux)_(\d+)_(\d+)_([a-z0-9_]+)")
REQUIRED_POLICY = re.compile(r"(?:manylinux_2_17|musllinux_1_2)_[a-z0-9_]+")
LEGACY_MANYLINUX = {
    "manylinux_2_5": "manylinux1",
    "manylinux_2_12": "manylinux2010",
    "manylinux_2_17": "manylinux2014",
}
RELEASE_PLATFORM = re.compile(
    r"(?:"
    r"(?:manylinux2014|manylinux_2_17)_(?:x86_64|i686|aarch64|armv7l|ppc64le|s390x)"
    r"|musllinux_1_2_(?:x86_64|i686|aarch64|armv7l)"
    r"|macosx_11_0_universal2|win_amd64|win32|win_arm64"
    r")"
)


def tools_python():
    env = Path(tempfile.mkdtemp(prefix="wheel-tools-"))
    venv.EnvBuilder(with_pip=True, clear=True, symlinks=sys.platform != "win32").create(env)
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    output([python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *TOOLS])
    output([python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--no-deps", TWINE])
    output([python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", *TWINE_DEPENDENCIES])
    return python


def output(command):
    command = [str(part) for part in command]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write(result.stdout + result.stderr)
        raise SystemExit(f"exit {result.returncode}: {' '.join(command)}")
    return result.stdout


def platform_tag(wheel):
    return wheel.name[:-len(".whl")].split("-")[-1]


def platform_tags(wheel):
    return set(platform_tag(wheel).split("."))


def wheel_tags(wheel):
    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist()
                    if n.count("/") == 1 and n.endswith(".dist-info/WHEEL"))
        lines = archive.read(name).decode("utf-8").splitlines()
    return [line.split(":", 1)[1].strip() for line in lines if line.startswith("Tag:")]


def wheel_platform_tags(wheel):
    return {tag.split("-", 2)[2] for tag in wheel_tags(wheel)}


def required_policy(tags):
    """The auditwheel policy that a platform's release tags promise, if it is Linux."""
    policies = [tag for tag in tags if POLICY.fullmatch(tag)]
    if len(policies) > 1:
        raise SystemExit(f"platform declares more than one auditwheel policy: {sorted(tags)}")
    if not policies:
        return None
    if not REQUIRED_POLICY.fullmatch(policies[0]):
        raise SystemExit(
            f"{policies[0]}: only the explicit manylinux2014 (manylinux_2_17) and "
            "musllinux_1_2 release policies are accepted")
    return policies[0]


def policy_satisfies(measured, required):
    """Whether a wheel measured as `measured` may carry `required`: same libc family
    and architecture, and no newer glibc/musl requirement than the release policy."""
    measured_match = POLICY_PARTS.fullmatch(measured)
    required_match = POLICY_PARTS.fullmatch(required)
    if not measured_match or not required_match:
        return False
    return (measured_match.group(1, 4) == required_match.group(1, 4)
            and (int(measured_match.group(2)), int(measured_match.group(3)))
            <= (int(required_match.group(2)), int(required_match.group(3))))


def release_tags(policy):
    """The explicit release platform tags produced for a measured auditwheel policy."""
    if not REQUIRED_POLICY.fullmatch(policy):
        raise SystemExit(
            f"{policy}: only the explicit manylinux2014 (manylinux_2_17) and "
            "musllinux_1_2 release policies are accepted")
    match = re.fullmatch(r"(manylinux_\d+_\d+)_([a-z0-9_]+)", policy)
    if match:
        legacy = LEGACY_MANYLINUX.get(match.group(1))
        return [f"{legacy}_{match.group(2)}", policy] if legacy else [policy]
    return [policy]


def auditwheel_show(python, wheel):
    report = json.loads(output([python, "-m", "auditwheel", "show", "--json", wheel]))
    return report.get("overall_tag") or "", report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("dist", type=Path)
    cli.add_argument("--pins", type=Path, help="Sealed platform pin file (native-source*.json)")
    cli.add_argument("--platform", help="Platform matrix cell id, platform tag or pin file")
    args = cli.parse_args()
    dist = args.dist.resolve()
    if not any(dist.glob("*.whl")):
        raise SystemExit(f"no wheels in {dist}")
    pins = None
    if args.pins or args.platform:
        pins = json.loads(args.pins.read_bytes()) if args.pins else platforms.pin_for(args.platform).pins
    expected = set(pins["wheel_platform_tags"]) if pins else None
    policy = required_policy(expected) if pins else None
    python = tools_python()
    for wheel in sorted(dist.glob("*.whl")):
        current = platform_tags(wheel)
        linux = bool(policy) or any(tag.startswith(("linux_", "manylinux", "musllinux")) for tag in current)
        if linux:
            measured, report = auditwheel_show(python, wheel)
            required = policy or measured
            if not REQUIRED_POLICY.fullmatch(required) or not policy_satisfies(measured, required):
                sys.stderr.write(json.dumps(report, indent=2) + "\n")
                raise SystemExit(
                    f"{wheel.name}: wheel requires {measured!r}, release policy is {required!r}")
            final = set(expected) if expected is not None else set(release_tags(required))
            if expected is not None and set(release_tags(required)) != expected:
                raise SystemExit(
                    f"{wheel.name}: pinned wheel_platform_tags {sorted(expected)} disagree with "
                    f"policy {required}")
            if current != final:
                output([python, "-m", "wheel", "tags", "--remove",
                        "--platform-tag", ".".join(sorted(final)), wheel])
                renamed = wheel.with_name(wheel.name.rsplit("-", 1)[0] + "-" + ".".join(sorted(final)) + ".whl")
                if not renamed.is_file():
                    raise SystemExit(f"{wheel.name}: wheel tags did not produce {renamed.name}")
                print(f"{wheel.name}: auditwheel policy {measured} -> {renamed.name}")
            else:
                print(f"{wheel.name}: auditwheel policy {measured}")
        elif expected is not None:
            if current != expected:
                raise SystemExit(
                    f"{wheel.name}: platform tags {sorted(current)} differ from pinned {sorted(expected)}")
    wheels = sorted(dist.glob("*.whl"))
    for wheel in wheels:
        current = platform_tags(wheel)
        if current != wheel_platform_tags(wheel):
            raise SystemExit(
                f"{wheel.name}: filename platform tags {sorted(current)} disagree with "
                f"WHEEL tags {sorted(wheel_platform_tags(wheel))}")
        bad = [tag for tag in sorted(current) if not RELEASE_PLATFORM.fullmatch(tag)]
        if bad:
            raise SystemExit(f"{wheel.name}: platform tags outside the release matrix: {bad}")
        if expected is not None and current != expected:
            raise SystemExit(
                f"{wheel.name}: platform tags {sorted(current)} differ from pinned {sorted(expected)}")
    print(output([python, "-m", "twine", "check", *wheels]), end="")
    evidence = [{"wheel": w.name, "tags": wheel_tags(w)} for w in wheels]
    for entry in evidence:
        print(f"wheel {entry['wheel']}: Tag {', '.join(entry['tags'])}")
    folder = Path.cwd() / ".ci-evidence"
    folder.mkdir(exist_ok=True)
    (folder / "wheel-tags.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
