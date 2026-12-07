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

echo "==> linking apsh (and the old name, ios) into ~/.local/bin"
mkdir -p "$HOME/.local/bin"
chmod +x apsh
ln -sf "$ROOT/apsh" "$HOME/.local/bin/apsh"
ln -sf "$ROOT/apsh" "$HOME/.local/bin/ios"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "note: add ~/.local/bin to your PATH" ;; esac

command -v ffmpeg >/dev/null || echo "note: 'brew install ffmpeg' enables screen recording"
echo "done. Plug in your iPhone, turn on Developer Mode, then run: apsh doctor"
