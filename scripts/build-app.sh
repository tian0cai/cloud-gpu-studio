#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

fail() {
  printf '错误：%s\n' "$1" >&2
  exit 1
}

[[ "$(uname -s)" == "Darwin" ]] || fail '此脚本用于 macOS。Windows/Linux 请使用对应平台的 Tauri 构建流程。'

command -v node >/dev/null 2>&1 || fail '未找到 Node.js。请安装 Node.js LTS（建议使用 nvm 或官方安装包），然后重新运行。'
command -v npm >/dev/null 2>&1 || fail '未找到 npm。请重新安装 Node.js LTS。'
command -v xcrun >/dev/null 2>&1 || fail '未找到 Xcode Command Line Tools。运行 `xcode-select --install` 完成安装后再试。'
command -v clang >/dev/null 2>&1 || fail '未找到 clang。请运行 `xcode-select --install` 安装 Xcode Command Line Tools。'
xcrun --show-sdk-path >/dev/null 2>&1 || fail '当前 Apple SDK 不可用。请在“系统设置 → 通用 → 软件更新”完成 Command Line Tools 安装，再运行 `sudo xcode-select --switch /Library/Developer/CommandLineTools`。'

case "$(uname -m)" in
  arm64|x86_64) ;;
  *) fail "不支持的 Mac 架构：$(uname -m)" ;;
esac

# Always use rustup's standard per-user locations instead of this repository's
# ignored `work/` toolchain or an inherited project-specific CARGO_HOME.
export CARGO_HOME="$HOME/.cargo"
export RUSTUP_HOME="$HOME/.rustup"
export RUSTUP_TOOLCHAIN=stable
export PATH="$CARGO_HOME/bin:$PATH"

if ! command -v rustup >/dev/null 2>&1; then
  echo '正在安装标准 Rust 工具链（rustup，stable）……'
  command -v curl >/dev/null 2>&1 || fail '安装 Rust 需要 curl。请先安装系统更新或 Xcode Command Line Tools。'
  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
  export PATH="$HOME/.cargo/bin:$PATH"
fi

command -v rustup >/dev/null 2>&1 || fail 'rustup 安装后仍不可用。请关闭终端重新打开，再运行 build.command。'
echo '检查并准备标准 Rust stable 工具链……'
rustup toolchain install stable --profile minimal

echo
echo "Node.js: $(node --version)"
echo "Rust:    $(rustc --version)"
echo "Cargo:   $(cargo --version)"
echo "SDK:     $(xcrun --show-sdk-path)"
echo

echo '安装锁定版本的前端依赖……'
npm ci

# A normal local build should work without the maintainer-only updater signing
# key. Override only updater artifact generation; the app and DMG are unchanged.
tauri_temp_dir="$(mktemp -d "${TMPDIR:-/tmp}/cloud-gpu-studio-tauri.XXXXXX")"
tauri_override="$tauri_temp_dir/tauri-override.json"
cleanup() {
  rm -f "$tauri_override"
  rmdir "$tauri_temp_dir" 2>/dev/null || true
}
trap cleanup EXIT
cat > "$tauri_override" <<'JSON'
{
  "bundle": {
    "createUpdaterArtifacts": false
  }
}
JSON

echo '构建 macOS 应用和 DMG……'
npm run tauri build -- --bundles app,dmg --config "$tauri_override"

# Always package through the Tauri CLI. A binary compiled with bare
# `cargo build --release` can point at the Vite dev server and appear blank.
app_binary="src-tauri/target/release/bundle/macos/Cloud GPU Studio.app/Contents/MacOS/cloud-gpu-studio"
[[ -x "$app_binary" ]] || fail "Tauri 没有生成预期的应用二进制：$app_binary"

echo
echo '打包完成：'
find src-tauri/target/release/bundle -maxdepth 2 -type f \( -name '*.dmg' -o -name '*.app.tar.gz' \) -print
printf '应用目录：%s/src-tauri/target/release/bundle/macos\n' "$PROJECT_DIR"
printf 'DMG 目录：%s/src-tauri/target/release/bundle/dmg\n' "$PROJECT_DIR"
