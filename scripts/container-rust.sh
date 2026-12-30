#!/usr/bin/env bash
# Provision the pinned Rust toolchain inside a wheel-build container.
#
# Mirrors the parsanol-py fleet template's container rules:
# * pypa manylinux2014/musllinux containers and the rust-cross
#   manylinux2014-cross images: rustup with the pinned toolchain (1.95.0;
#   the same toolchain ci.yml uses on the host runners);
# * Alpine musl images for i686/armv7l: rustup ships no i686-unknown-linux-musl
#   host and upstream armv7-unknown-linux-musleabihf std cannot produce
#   cdylibs, so those two cells use Alpine's packaged rust, whose host triple
#   is dynamic-linking enabled (i586-alpine-linux-musl /
#   armv7-alpine-linux-musleabihf).
set -euo pipefail

toolchain="${RUST_TOOLCHAIN:-1.95.0}"

if command -v cargo >/dev/null 2>&1 && command -v rustc >/dev/null 2>&1; then
    rustc -vV | sed -n 's/^host: /container rust host: /p'
    exit 0
fi

if command -v git >/dev/null 2>&1; then
    true
elif command -v apk >/dev/null 2>&1; then
    apk add --no-cache -q git
else
    echo "container-rust: git is required to fetch the pinned native sources" >&2
    exit 1
fi

arch="$(uname -m)"
case "$arch" in
    armv7l | armv8l | i686 | i586)
        if command -v apk >/dev/null 2>&1; then
            apk add -q rust cargo \
                --repository http://dl-cdn.alpinelinux.org/alpine/edge/main \
                --allow-untrusted
            rustc -vV | sed -n 's/^host: /container rust host: /p'
            exit 0
        fi
        ;;
esac

curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs \
    | sh -s -- -y --profile minimal --default-toolchain "$toolchain"
export PATH="$HOME/.cargo/bin:$PATH"
rustc -vV | sed -n 's/^host: /container rust host: /p'
