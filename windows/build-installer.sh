#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"

APP_VERSION=$(cat ../VERSION)
PY_VERSION=3.12.8
WORK_DIR="${WORK_DIR:-/tmp/buddesk-winbuild}"
STAGE="$WORK_DIR/stage"
OUT_DIR="$(pwd)/../dist"
OUT_FILE="BudDesk-Setup-${APP_VERSION}.exe"

mkdir -p "$WORK_DIR" "$OUT_DIR"
WHEELS=$(mktemp -d "$WORK_DIR/wheels.XXXXXXXX")
trap 'rm -rf -- "$WHEELS"' EXIT

EMBED_ZIP="$WORK_DIR/python-${PY_VERSION}-embed-amd64.zip"
if [[ ! -f "$EMBED_ZIP" ]]; then
  echo "Downloading Python ${PY_VERSION} embeddable amd64..."
  curl -fsSL -o "$EMBED_ZIP" "https://www.python.org/ftp/python/${PY_VERSION}/python-${PY_VERSION}-embed-amd64.zip"
fi

# Digest published in python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip.sigstore
echo "8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb  $EMBED_ZIP" | sha256sum --check --strict

PIP_BIN="${PIP_BIN:-}"
if [[ -z "$PIP_BIN" ]]; then
  for candidate in pip3 pip "$HOME/miniforge3/bin/pip3" "$HOME/miniconda3/bin/pip3"; do
    if command -v "$candidate" >/dev/null 2>&1; then
      PIP_BIN="$(command -v "$candidate")"
      break
    elif [[ -x "$candidate" ]]; then
      PIP_BIN="$candidate"
      break
    fi
  done
fi

[[ -n "$PIP_BIN" ]] || { echo "pip3 not found; set PIP_BIN=/path/to/pip3"; exit 1; }
"$PIP_BIN" download --require-hashes \
  --dest "$WHEELS" \
  --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 \
  --only-binary=:all: -r installer-requirements.lock

echo "Staging standalone Windows bundle..."
rm -rf -- "$STAGE"
mkdir -p "$STAGE/python/Lib/site-packages"

python3 - "$EMBED_ZIP" "$WHEELS" "$STAGE" <<'PY'
from pathlib import Path
import sys
import zipfile

embed_zip, wheels_dir, stage_dir = map(Path, sys.argv[1:])
py_dir = stage_dir / "python"
site_dir = py_dir / "Lib" / "site-packages"

with zipfile.ZipFile(embed_zip) as zf:
    zf.extractall(py_dir)

for whl in sorted(wheels_dir.glob("*.whl")):
    print("  Unpacking", whl.name)
    with zipfile.ZipFile(whl) as zf:
        zf.extractall(site_dir)

# Remove unnecessary PySide6 modules/tools/translations to keep Setup.exe lean & fast.
pyside = site_dir / "PySide6"
if pyside.exists():
    keep_qt_dlls = {
        "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Network.dll",
        "Qt6Svg.dll", "Qt6SvgWidgets.dll", "Qt6OpenGL.dll",
    }
    keep_pyds = {
        "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "QtNetwork.pyd",
        "QtSvg.pyd", "QtSvgWidgets.pyd",
    }
    for f in list(pyside.glob("Qt6*.dll")):
        if f.name not in keep_qt_dlls:
            f.unlink()
    for f in list(pyside.glob("Qt*.pyd")):
        if f.name not in keep_pyds:
            f.unlink()
    for f in list(pyside.glob("Qt*.pyi")):
        f.unlink()
    for f in list(pyside.glob("*.exe")):
        f.unlink()
    for name in ("translations", "typesystems", "glue", "include", "examples", "scripts", "qml", "metatypes", "lib"):
        target = pyside / name
        if target.exists():
            import shutil
            shutil.rmtree(target)
    qml_dll = pyside / "pyside6qml.abi3.dll"
    if qml_dll.exists():
        qml_dll.unlink()
    # Keep only essential Qt plugins
    plugins = pyside / "plugins"
    if plugins.exists():
        import shutil
        keep_plugins = {"platforms", "iconengines", "imageformats", "styles", "tls"}
        for child in list(plugins.iterdir()):
            if child.name not in keep_plugins:
                shutil.rmtree(child)
        platforms = plugins / "platforms"
        if platforms.exists():
            for dll in list(platforms.glob("*.dll")):
                if dll.name not in ("qwindows.dll",):
                    dll.unlink()
        imgfmt = plugins / "imageformats"
        if imgfmt.exists():
            for dll in list(imgfmt.glob("*.dll")):
                if dll.name not in ("qico.dll", "qsvg.dll"):
                    dll.unlink()
        # Note: OpenGL / software fallback DLLs stay untouched so PySide6 renders on all GPUs/VMs.

# Configure python312._pth so pythonw.exe finds Bud Desk modules AND site-packages.
pth = next(py_dir.glob("python*._pth"))
pth.write_text("python312.zip\n.\n..\nLib\\site-packages\nimport site\n", encoding="ascii")
PY

# Copy Bud Desk Windows app files & assets
for file in \
  bud_desk_win.py updates.py panels_win.py device_actions_win.py devices_win.py audio_win.py listening.py \
  oneplus_win.py bud_tools.py galaxy.py soundcore.py airpods_meta.py aap_device.py tray_win.py style.qss \
  bud-desk.svg bud-desk.ico README.md; do
  cp "$file" "$STAGE/$file"
done

cp ../VERSION ../LICENSE ../THIRD_PARTY_NOTICES.md "$STAGE/"
cp -r ../licenses "$STAGE/"
cp qt-sources.sha256 "$STAGE/licenses/"
cp -r ../artwork "$STAGE/"
# Include only the explicitly supplied component, even when reusing a build directory.
if [[ -n "${AAP_DRIVER_SETUP:-}" ]]; then
  cp -- "$AAP_DRIVER_SETUP" "$WORK_DIR/aap-driver-setup.exe"
else
  python3 -c 'from pathlib import Path; import sys; Path(sys.argv[1]).unlink(missing_ok=True)' "$WORK_DIR/aap-driver-setup.exe"
fi
cp installer.nsi remove-installation.ps1 "$WORK_DIR/"

echo "Building $OUT_DIR/$OUT_FILE with NSIS..."
if command -v makensis >/dev/null 2>&1; then
  makensis -V3 \
    -DAPP_VERSION="$APP_VERSION" \
    -DSTAGE_DIR="$STAGE" \
    -DOUT_FILE="$OUT_DIR/$OUT_FILE" \
    "$WORK_DIR/installer.nsi"
else
  docker run --rm \
    -v "$WORK_DIR:/work" \
    -v "$OUT_DIR:/out" \
    ubuntu:24.04 \
    bash -euo pipefail -c "
      apt-get update -qq >/dev/null
      DEBIAN_FRONTEND=noninteractive apt-get install -y -qq nsis >/dev/null
      makensis -V3 -DAPP_VERSION='${APP_VERSION}' -DSTAGE_DIR=/work/stage -DOUT_FILE=/out/${OUT_FILE} /work/installer.nsi
      chown '$(id -u):$(id -g)' /out/${OUT_FILE}
    "
fi

ls -lh "$OUT_DIR/$OUT_FILE"
