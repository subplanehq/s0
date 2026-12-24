#!/bin/sh
# S0_BIN=FILE uses a binary that is already built.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
PATH="$HOME/.blood/bin:$PATH"
. "$here/VERSIONS"
version="$(sed -n 's/^pub const RELEASE: str = "\(.*\)"$/\1/p' "$root/src/server/main.blood")"
[ -n "$version" ] || { echo "no RELEASE in src/server/main.blood" >&2; exit 1; }

out="$root/.blood/deploy"
name="s0-$version-linux-x86_64"
rm -rf "${out:?}/$name" "$out/image"
mkdir -p "$out/image/licenses" "$out/$name"

if [ -n "${S0_BIN:-}" ]; then cp "$S0_BIN" "$out/image/s0"
else # Without this, the binary needs glibc 2.36, which Ubuntu 22.04 and RHEL 9 don't have.
    (cd "$root" && blood pkg fetch && BLOOD_NO_RELR=1 blood build server.main --lto thin -o "$out/image/s0"); fi
chmod 755 "$out/image/s0"

box="$(docker create "$CADDY_IMAGE")"
trap 'docker rm -f "$box" >/dev/null' EXIT
docker cp -q "$box:/usr/bin/caddy" "$out/image/caddy"
docker cp -q "$box:/etc/ssl/certs/ca-certificates.crt" "$out/image/ca-certificates.crt" # The base image has none.
echo "caddy $CADDY_VERSION, Apache License 2.0, https://github.com/caddyserver/caddy" > "$out/image/licenses/NOTICE"
cp "$here/licenses/"* "$out/image/licenses/"

cp "$here/Caddyfile" "$here/entrypoint.sh" "$out/image/"
chmod 755 "$out/image/entrypoint.sh"
docker build -q --build-arg "BASE_IMAGE=$BASE_IMAGE" -f "$here/Dockerfile" -t "s0:$version" "$out/image"

cp -R "$out/image/s0" "$out/image/caddy" "$out/image/licenses" "$here/Caddyfile" "$here/systemd/"* "$here/install.sh" "$here/README.md" "$out/$name/"
(cd "$out/$name" && find . -type f ! -name SHA256SUMS -exec sha256sum {} + > SHA256SUMS)
tar -C "$out" --owner=0 --group=0 -czf "$out/$name.tar.gz" "$name"
echo "built image s0:$version and $out/$name.tar.gz"
