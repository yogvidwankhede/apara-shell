#!/bin/sh
# One-time setup on macOS: Python environment, OCR helper, `ios` on your PATH.
set -e
cd "$(dirname "$0")"
ROOT="$(pwd)"

[ "$(uname)" = "Darwin" ] || { echo "macOS is required."; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required (brew install python)."; exit 1; }
command -v swiftc >/dev/null || { echo "Xcode or its command line tools are required (xcode-select --install)."; exit 1; }

echo "==> Python environment (.venv)"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "==> OCR helper (Apple Vision)"
swiftc -O bin/ocr.swift -o bin/ocr

echo "==> linking apara into ~/.local/bin (apsh and ios are aliases)"
mkdir -p "$HOME/.local/bin"
chmod +x apara
ln -sf "$ROOT/apara" "$HOME/.local/bin/apsh"
ln -sf "$ROOT/apara" "$HOME/.local/bin/ios"
# never take the name away from a different program that already provides `apara`
existing="$(command -v apara 2>/dev/null || true)"
if [ -z "$existing" ] || [ "$(readlink "$existing" 2>/dev/null)" = "$ROOT/apara" ]; then
  ln -sf "$ROOT/apara" "$HOME/.local/bin/apara"
else
  echo "note: 'apara' already exists at $existing, so it was left alone. Use 'apsh' instead."
fi
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "note: add ~/.local/bin to your PATH" ;; esac

command -v ffmpeg >/dev/null || echo "note: 'brew install ffmpeg' enables screen recording"
echo "done. Plug in your iPhone, turn on Developer Mode, then run: apsh doctor"
