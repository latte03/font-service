#!/bin/bash
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
PRODUCT_DIR="$(cd "$HERE/.." && pwd)"
APP_NAME=font-service
VERSION=0.5.1
ARCH=x86
OUT="${1:-$PRODUCT_DIR/dist/$APP_NAME-$VERSION-$ARCH.fpk}"
PYTHON="${PYTHON:-python3}"
FNPACK="${FNPACK:-fnpack}"
BUILD_TMP="${TMPDIR:-/tmp}/$APP_NAME-fnpack-$$"
ASSETS_DIR="$PRODUCT_DIR/src/font_service/web/static"

say() { printf '%s\n' "$*"; }
fatal() { printf 'FATAL: %s\n' "$*" >&2; exit 1; }

command -v "$FNPACK" >/dev/null 2>&1 || fatal "fnpack 不在 PATH"
[ -f "$ASSETS_DIR/index.html" ] || fatal "缺前端构建产物；先运行 cd frontend && npm ci && npm run build"
[ -f "$HERE/package/manifest" ] || fatal "缺 fpk/package/manifest"
grep -Eq "^version[[:space:]]*=[[:space:]]*$VERSION[[:space:]]*$" "$HERE/package/manifest" || fatal "manifest 版本不是 $VERSION"

BUILD_DIR="$(mktemp -d "${TMPDIR:-/tmp}/$APP_NAME-build-XXXXXX")"
trap 'rm -rf "$BUILD_DIR" "$BUILD_TMP"' EXIT
cp -R "$HERE/package/." "$BUILD_DIR/"
mkdir -p "$BUILD_DIR/app/src"
tar -C "$PRODUCT_DIR" --exclude='__pycache__' --exclude='*.pyc' --exclude='*.egg-info' -cf - requirements.txt src LICENSE | tar -xf - -C "$BUILD_DIR/app/src"

for file in "$BUILD_DIR"/cmd/* "$BUILD_DIR"/app/*.sh; do
  chmod +x "$file"
  if grep -q "$(printf '\r')" "$file"; then fatal "CRLF: $file"; fi
done

mkdir -p "$BUILD_TMP"
(cd "$BUILD_TMP" && "$FNPACK" build -d "$BUILD_DIR")
PRODUCED="$(find "$BUILD_TMP" -maxdepth 1 -type f -name '*.fpk' | head -1 || true)"
[ -n "$PRODUCED" ] || fatal "fnpack 未产出 FPK"

case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*)
    say "修正 Windows fnpack 丢失的执行位"
    mkdir -p "$(dirname "$OUT")"
    "$PYTHON" "$HERE/tools/fix_fpk_modes.py" "$PRODUCED" "$OUT.fixed"
    mv "$OUT.fixed" "$OUT"
    ;;
esac

if [ ! -f "$OUT" ]; then
  mkdir -p "$(dirname "$OUT")"
  cp "$PRODUCED" "$OUT"
fi
say "产物：$OUT"
sha256sum "$OUT"
stat -c '大小：%s 字节' "$OUT"
