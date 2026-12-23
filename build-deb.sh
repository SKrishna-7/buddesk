#!/usr/bin/env bash
set -euo pipefail
umask 022
cd -- "$(dirname -- "$0")"

version=$(cat VERSION)
package=bud-desk
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT
root="$stage/root"
share="$root/usr/share"
app_id=io.github.buddesk.Panel

# Stage the same application, resources and menu entry as the user installer.
XDG_DATA_HOME="$share" ./install.sh
install -d "$share/doc/$package"
cat LICENSE THIRD_PARTY_NOTICES.md licenses/GPL-3.0.txt > "$share/doc/$package/copyright"
sed -i 's|^Exec=.*|Exec=bud-desk|' "$share/applications/$app_id.desktop"
chmod 644 "$share/applications/$app_id.desktop"
install -d "$root/usr/bin" "$root/DEBIAN"
ln -s ../share/bud-desk/bud_desk.py "$root/usr/bin/bud-desk"

cat > "$root/DEBIAN/control" <<EOF
Package: $package
Version: $version
Architecture: all
Section: sound
Priority: optional
Maintainer: Bud Desk contributors <bud-desk@localhost.invalid>
Installed-Size: $(du -sk "$root/usr" | cut -f1)
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-3.0, gir1.2-girepository-2.0, gnome-shell, gnome-control-center, bluez, upower, librsvg2-common, libayatana-appindicator3-1
Recommends: gnome-shell-extension-appindicator
Description: Bluetooth headphone battery and listening controls for GNOME
 View battery levels, connect headphones, and manage volume and sound output.
 Compatible AirPods and HeyMelody models offer additional listening controls.
EOF

(cd "$root" && find usr -type f -print0 | LC_ALL=C sort -z | xargs -0 md5sum > DEBIAN/md5sums)
archive="${package}_${version}_all.deb"
dpkg-deb --root-owner-group --build "$root" "$stage/$archive"
install -d dist
install -m 644 "$stage/$archive" "dist/$archive"
echo "Built dist/$archive"
