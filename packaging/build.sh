#!/usr/bin/env bash
# Gera os instaladores .deb, .rpm e .AppImage em dist-packages/.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PKG="git-graph-visualizer"
VERSION="$(sed -n 's/^version = "\(.*\)"/\1/p' "$ROOT/pyproject.toml" | head -n1)"
MAINTAINER="gabicjo <gabriebs@proton.me>"

OUT="$ROOT/dist-packages"
WORK="$ROOT/.build"
STAGE="$WORK/stage"
APPIMAGE_TOOL="$WORK/appimagetool-x86_64.AppImage"

log() { printf '\n==> %s\n' "$*"; }

if [[ -z "$VERSION" ]]; then
    echo "erro: versão não encontrada em pyproject.toml" >&2
    exit 1
fi

if [[ -n "$(git -C "$ROOT" status --porcelain)" ]]; then
    echo "erro: a árvore git não está limpa. Faça commit das mudanças antes." >&2
    git -C "$ROOT" status --short >&2
    exit 1
fi

log "versão $VERSION"
rm -rf "$WORK" "$OUT"
mkdir -p "$OUT" "$WORK"

log "ambiente de build (PyInstaller + PySide6)"
uv venv --quiet -p 3.15 "$WORK/venv"
uv pip install --quiet --python "$WORK/venv/bin/python" \
    "pyinstaller>=6.22" "pyside6-essentials>=6.12.1"

log "bundle PyInstaller"
"$WORK/venv/bin/python" -m PyInstaller \
    --noconfirm --clean --log-level WARN \
    --distpath "$WORK/dist" --workpath "$WORK/pyinstaller" \
    "$ROOT/packaging/$PKG.spec"

log "árvore de instalação"
mkdir -p "$STAGE/opt/$PKG" "$STAGE/usr/bin" \
    "$STAGE/usr/share/applications" "$STAGE/usr/share/icons/hicolor"
cp -a "$WORK/dist/$PKG/." "$STAGE/opt/$PKG/"
cat > "$STAGE/usr/bin/$PKG" <<EOF
#!/bin/sh
exec /opt/$PKG/$PKG "\$@"
EOF
chmod 755 "$STAGE/usr/bin/$PKG"
install -m 644 "$ROOT/packaging/$PKG.desktop" \
    "$STAGE/usr/share/applications/$PKG.desktop"
"$WORK/venv/bin/python" "$ROOT/packaging/make_icons.py" \
    "$ROOT/icon.png" "$STAGE/usr/share/icons/hicolor"

# --------------------------------------------------------------------------
log "pacote .deb"
DEB_ROOT="$WORK/deb"
mkdir -p "$DEB_ROOT/DEBIAN"
cp -a "$STAGE/." "$DEB_ROOT/"
cat > "$DEB_ROOT/DEBIAN/control" <<EOF
Package: $PKG
Version: $VERSION
Section: vcs
Priority: optional
Architecture: amd64
Maintainer: $MAINTAINER
Installed-Size: $(du -sk --exclude=DEBIAN "$DEB_ROOT" | cut -f1)
Depends: git, libc6, libstdc++6, libgl1, libegl1, libfontconfig1, libfreetype6, libglib2.0-0, libdbus-1-3, libx11-xcb1, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-xinerama0, libxcb-xkb1, libxcb-sync1, libxi6, libsm6, libice6
Description: Visualizador de grafo e histórico de repositórios Git
 Aplicativo desktop em Qt6 (PySide6) para visualizar repositórios Git locais:
 status da working tree e histórico com grafo de branches, além de preparar
 arquivos, criar commits e gerenciar branches.
EOF
cat > "$DEB_ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
exit 0
EOF
cat > "$DEB_ROOT/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi
exit 0
EOF
chmod 755 "$DEB_ROOT/DEBIAN/postinst" "$DEB_ROOT/DEBIAN/postrm"
(cd "$DEB_ROOT" && find . -path ./DEBIAN -prune -o -type f -print | sed 's|^\./||' \
    | xargs -r md5sum > DEBIAN/md5sums)
chmod 644 "$DEB_ROOT/DEBIAN/md5sums"

DEB_TMP="$WORK/deb-archive"
mkdir -p "$DEB_TMP"
printf '2.0\n' > "$DEB_TMP/debian-binary"
tar -C "$DEB_ROOT/DEBIAN" --owner=0 --group=0 --numeric-owner -cf - . | xz -9 > "$DEB_TMP/control.tar.xz"
tar -C "$DEB_ROOT" --exclude=./DEBIAN --owner=0 --group=0 --numeric-owner -cf - . | xz -9 > "$DEB_TMP/data.tar.xz"
(cd "$DEB_TMP" && ar rcs "$OUT/${PKG}_${VERSION}_amd64.deb" \
    debian-binary control.tar.xz data.tar.xz)
echo "gerado: ${PKG}_${VERSION}_amd64.deb"

# --------------------------------------------------------------------------
log "pacote .rpm"
# rpmbuild não aceita parênteses/espaços no _topdir (a expansão sai sem
# aspas no script de %install), então usa um diretório temporário.
RPM_TOP="$(mktemp -d /tmp/ggv-rpm.XXXXXX)"
mkdir -p "$RPM_TOP"/{SOURCES,SPECS,BUILD,BUILDROOT,RPMS,SRPMS}
tar -C "$STAGE" --owner=0 --group=0 --numeric-owner -czf "$RPM_TOP/SOURCES/stage.tar.gz" .
sed "s|@VERSION@|$VERSION|g" "$ROOT/packaging/$PKG.spec.in" > "$RPM_TOP/SPECS/$PKG.spec"
rpmbuild -bb --quiet \
    --define "_topdir $RPM_TOP" \
    "$RPM_TOP/SPECS/$PKG.spec" >/dev/null
find "$RPM_TOP/RPMS" -name '*.rpm' -exec cp -v {} "$OUT/" \;
rm -rf "$RPM_TOP"

# --------------------------------------------------------------------------
log "pacote .AppImage"
APPDIR="$WORK/AppDir"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor"
cp -a "$WORK/dist/$PKG" "$APPDIR/usr/bin/$PKG"
install -m 755 "$ROOT/packaging/AppRun" "$APPDIR/AppRun"
install -m 644 "$ROOT/packaging/$PKG.desktop" "$APPDIR/$PKG.desktop"
cp -a "$STAGE/usr/share/icons/hicolor/." "$APPDIR/usr/share/icons/hicolor/"
cp "$STAGE/usr/share/icons/hicolor/256x256/apps/$PKG.png" "$APPDIR/$PKG.png"
cp "$APPDIR/$PKG.png" "$APPDIR/.DirIcon"

if [[ ! -x "$APPIMAGE_TOOL" ]]; then
    curl -fsSL -o "$APPIMAGE_TOOL" \
        https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod +x "$APPIMAGE_TOOL"
fi
ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$APPIMAGE_TOOL" --no-appstream \
    "$APPDIR" "$OUT/${PKG}_${VERSION}_x86_64.AppImage"
echo "gerado: ${PKG}_${VERSION}_x86_64.AppImage"

log "pronto"
ls -lh "$OUT"
