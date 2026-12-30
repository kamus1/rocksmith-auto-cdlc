#!/bin/sh
# Builds RsBuild for the browser into build/wasm/rsbuild/ (needs the .NET 10 SDK, git and patch).
# .NET has no AES or MD5 in the browser, nor can it wait for a read there: rocksmith2014-net.patch changes that in a
# copy of Rocksmith2014.NET, so the submodule stays as it is.
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SUB="$ROOT/external/Rocksmith2014.NET"
PATCH="$ROOT/src/RsBuild.Core/rocksmith2014-net.patch"
W="$ROOT/build/wasm"
NET="$W/Rocksmith2014.NET"

STAMP="$(git -C "$SUB" rev-parse HEAD) $(git hash-object "$PATCH")"
if [ "$(cat "$NET/.stamp" 2>/dev/null)" != "$STAMP" ]; then
    rm -rf "$NET" && mkdir -p "$NET"
    git -C "$SUB" archive HEAD | tar x -C "$NET"
    patch -s -d "$NET" -p1 < "$PATCH"
    echo "$STAMP" > "$NET/.stamp"
fi
rm -rf "$W/rsbuild"
dotnet publish "$ROOT/src/RsBuild.Wasm" -c Release -o "$W/rsbuild" -v q
echo "$W/rsbuild/wwwroot"
