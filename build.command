#!/bin/bash

# Finder runs .command files in Terminal. Keep this wrapper tiny so the real
# build logic remains reusable from a shell and easy to maintain.
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

echo "Cloud GPU Studio — macOS 本地打包"
echo "项目目录：$PROJECT_DIR"
echo

if "$PROJECT_DIR/scripts/build-app.sh"; then
  echo
  echo "打包完成。按回车打开产物目录。"
  read -r
  open "$PROJECT_DIR/src-tauri/target/release/bundle/dmg"
else
  result=$?
  echo
  echo "打包失败（退出码 $result）。请查看上方错误信息。"
  echo "按回车关闭此窗口。"
  read -r
  exit "$result"
fi
