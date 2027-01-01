# Native OMML Python transport

The wheel carries the generated Rust OMML model library compiled into a
PyO3 extension module (`omml._native`, abi3-py310, one wheel per platform for
Python 3.10+). `omml.parse(xml, root="OMath")` returns its generated model
JSON. `omml.roundtrip(xml, root="OMath")` returns its XML serialization.
All 186 model names are accepted as explicit roots. `Runtime()` wraps the
extension; no external library, receipt or environment override is involved.

Typed refusals expose the native contract, including its model and
attribute location. `OMMLError` carries `.category` (`invalid_argument`,
`contract`, `serialization` or `runtime`), `.contract` and `.detail`.
Source scalar bindings preserve OMML coordinate and integer
representations. DateTime uses a qualified ISO input profile;
Ruby's broader DateTime.parse language is outside that profile.

## Build

Source builds require Git and a Rust toolchain:

```sh
python -m pip install maturin
python -m maturin develop --release
python -m unittest discover -s tests -v
```

`pyproject.toml` points maturin at `native/Cargo.toml`, which pins the
omml-rs engine revision and its `python-extension` feature; `native/Cargo.lock`
locks the build. `ci/native-source.json` records the same engine revision as
the CI pin, and `scripts/ci.py` verifies `native/Cargo.toml` and
`native/Cargo.lock` against it before building.

## CI and release wheels

`ci.yml` builds the extension wheel with maturin (`scripts/ci.py build-wheel`),
installs it in a fresh environment and runs the installed tests on Ubuntu,
macOS and Windows across supported Python versions, then replays the pinned
plurimath-testsuite OMML generation against the installed wheel. `wheels.yml`
builds the 14-platform release wheel matrix with `PyO3/maturin-action`
(manylinux2014 x86_64/i686/aarch64/armv7l/ppc64le/s390x, musllinux_1_2
x86_64/i686/aarch64/armv7l, macOS universal2, win_amd64/win32/win_arm64),
smokes each installed wheel on the platform that built it, and uploads it as
a `wheels-<dist>` artifact. Publishing to PyPI is the separate, owner-gated
`publish.yml` (trusted publishing).
