# Native OMML Python transport

The host-platform wheel bundles the generated Rust OMML model library.
`omml.parse(xml, root="OMath")` returns its generated model JSON.
`omml.roundtrip(xml, root="OMath")` returns its XML serialization.
All 186 model names are accepted as explicit roots. `Runtime(path)`
supports a caller-managed ABI library.

Typed refusals expose the native contract, including its model and
attribute location. Source scalar bindings preserve OMML coordinate and
integer representations. DateTime uses a qualified ISO input profile;
Ruby's broader DateTime.parse language is outside that profile.

Release wheels cover 14 platforms (`scripts/platforms.py`), each sealed by its
own pin at the repository root: `native-source.json` is the default
`linux_x86_64` pin, and every other cell has
`native-source.<platform_tag>.json`. Each pin carries the shared provenance
pins (source commit, Cargo.lock digest, dependency revisions, bundled data,
features) plus the target triple(s), the cdylib name (`libomml.so`,
`libomml.dylib`, `omml.dll`), the receipt platform tag the wheel is built with
(`linux_<arch>`, `linux_musl_<arch>`, `macosx_11_0_universal2`, `win_*`) and
the explicit release platform tags (`manylinux2014_<arch>` /
`manylinux_2_17_<arch>` pair, `musllinux_1_2_<arch>`,
`macosx_11_0_universal2`, `win_*`). `scripts/ci.py` steps accept
`--platform <cell|tag|pin>` and default to the host's cell.

The native cdylib is built from the pinned source inside each platform's own
environment: pinned manylinux2014/musllinux containers (rust-cross images for
ppc64le/s390x/armv7l gnu) for Linux, native runners for Windows and macOS
(where both slices are built and `lipo`d into one universal2 `libomml.dylib`).
Linux wheels are auditwheel-checked against the required `manylinux_2_17` or
`musllinux_1_2` policy and retagged to the explicit release platform tags; no
wheel leaves the build with a `linux_*` tag. Musl wheels link Rust's unwinder
against `libgcc_s.so.1`, which the musllinux policy does not whitelist, so the
musl native build links the cdylib with an `$ORIGIN` rpath and bundles the
build environment's `libgcc_s.so.1` beside `libomml.so`; the build receipt
records its digest and the wheel runtime verifies it like the cdylib itself.

Windows x86_64 wheels use the independently sealed `native-source.win_amd64.json`
and bundle `omml.dll`. The qualified production build uses
`--config profile.dev.package.omml-rs.opt-level=1` with debug information and
incremental compilation disabled; SDK optimization remains zero. An unoptimized
debug build overflowed the Windows caller stack at depth 64, so it is not shipped.
The production artifact passes default-caller depths 16/64 parse, XML write and model
JSON, and typed source-parser refusal/reuse at 128/256 without changing stack size
or parser limits. The existing source namespace, coordinate formatting and
DateTime profile limitations still apply.

For preparation on a source-validation host, use `scripts/build-wheel.py` with
`--platform-tag win_amd64 --prepare-dir DIR --target-metadata WINDOWS_METADATA`
and the normal pinned library, source and source-metadata arguments. Build the
actual wheel on Windows with `OMML_NATIVE` and `OMML_NATIVE_RECEIPT` pointing at
the qualified DLL and prepared `build-info.json`. Neither variable is required
after installation. Linux defaults and seals remain in `native-source.json`.

Public source builds use the exact merged native commit and Cargo.lock, then
validate a per-build receipt against the actual library and Cargo metadata.
Historical e958 prebuilt pins are preserved under `ci/historical-native-pins`;
they are not claimed as artifacts of the newer public source.
