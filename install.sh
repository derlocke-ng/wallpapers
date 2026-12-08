#!/usr/bin/env bash
# Install the phoenix / kiwi-network wallpapers.
#
#   ./install.sh              # for the current user (~/.local/share)
#   sudo ./install.sh --system  # for everyone (/usr/share), e.g. when building phoenix-desktop
#   ./install.sh --uninstall [--system]
#
# Every wallpaper is a dark/light pair. GNOME and KDE Plasma (6+) get both
# variants registered, so the wallpaper follows the system dark/light style.
# Other desktops: just pick a file from the backgrounds folder.
set -euo pipefail

cd "$(dirname "$0")"
SCOPE=user
ACTION=install
for arg in "$@"; do
    case "$arg" in
        --system) SCOPE=system ;;
        --uninstall) ACTION=uninstall ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 1 ;;
    esac
done

if [[ $SCOPE == system ]]; then
    SHARE=/usr/share
else
    SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
fi
BG="$SHARE/backgrounds/phoenix"
GNOME_XML="$SHARE/gnome-background-properties/phoenix-wallpapers.xml"
KDE="$SHARE/wallpapers"
RES=3840x2160

declare -A NAMES=(
    [firebird-lowpoly]="Firebird Low-Poly"
    [firebird-line]="Firebird Line Art"
    [kiwi-slice-violet]="Kiwi Slice Violet"
    [kiwi-slice-ember]="Kiwi Slice Ember"
    [network-mesh]="Kiwi Network Mesh"
    [network-mesh-ember]="Kiwi Network Mesh Ember"
    [network-mesh-forest]="Kiwi Network Mesh Forest"
    [network-mesh-rose]="Kiwi Network Mesh Rose"
    [network-mesh-rainbow]="Kiwi Network Mesh Rainbow"
    [kiwi-spectrum]="Kiwi Spectrum"
    [kiwi-wheel]="Kiwi Wheel"
    [ripple-violet]="Ripple Violet"
    [ripple-ember]="Ripple Ember"
    [ripple-teal]="Ripple Teal"
    [ripple-crimson]="Ripple Crimson"
    [ripple-honey]="Ripple Honey"
    [ripple-forest]="Ripple Forest"
    [ripple-ocean]="Ripple Ocean"
    [ripple-graphite]="Ripple Graphite"
)
ORDER=(firebird-lowpoly firebird-line kiwi-slice-violet kiwi-slice-ember
       network-mesh network-mesh-ember network-mesh-forest network-mesh-rose network-mesh-rainbow kiwi-spectrum kiwi-wheel
       ripple-violet ripple-ember ripple-teal ripple-crimson ripple-honey ripple-forest ripple-ocean ripple-graphite)

kde_dir() { echo "$KDE/Phoenix-${1}"; }

if [[ $ACTION == uninstall ]]; then
    rm -rf "$BG" "$GNOME_XML"
    for id in "${ORDER[@]}"; do rm -rf "$(kde_dir "$id")"; done
    echo "removed phoenix wallpapers from $SHARE"
    exit 0
fi

# 1. the images
install -d "$BG"
install -m644 "$RES"/*.png "$BG/"

# 2. GNOME: one entry per pair, with the dark variant
install -d "$(dirname "$GNOME_XML")"
{
    echo '<?xml version="1.0" encoding="UTF-8"?>'
    echo '<!DOCTYPE wallpapers SYSTEM "gnome-wp-list.dtd">'
    echo '<wallpapers>'
    for id in "${ORDER[@]}"; do
        cat <<EOF
  <wallpaper deleted="false">
    <name>${NAMES[$id]}</name>
    <filename>$BG/$id-light.png</filename>
    <filename-dark>$BG/$id-dark.png</filename-dark>
    <options>zoom</options>
    <shade_type>solid</shade_type>
  </wallpaper>
EOF
    done
    echo '</wallpapers>'
} > "$GNOME_XML"
chmod 644 "$GNOME_XML"

# 3. KDE Plasma: a wallpaper package per pair (images/ + images_dark/), linked to the files above
for id in "${ORDER[@]}"; do
    d=$(kde_dir "$id")
    install -d "$d/contents/images" "$d/contents/images_dark"
    ln -sf "$BG/$id-light.png" "$d/contents/images/$RES.png"
    ln -sf "$BG/$id-dark.png" "$d/contents/images_dark/$RES.png"
    cat > "$d/metadata.json" <<EOF
{
    "KPlugin": {
        "Id": "Phoenix-$id",
        "Name": "${NAMES[$id]}",
        "Authors": [{ "Name": "derlocke-ng" }],
        "License": "see https://github.com/derlocke-ng/wallpapers"
    }
}
EOF
done

echo "installed ${#ORDER[@]} wallpaper pairs to $BG"
echo "GNOME: Settings > Appearance.  KDE: Desktop > Configure Desktop and Wallpaper."
