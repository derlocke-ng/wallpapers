#!/usr/bin/env bash
# Install the phoenix / kiwi-network wallpapers.
#
#   ./install.sh                  # main set, for the current user (~/.local/share)
#   sudo ./install.sh --system    # for everyone (/usr/share), e.g. when building phoenix-desktop
#   ./install.sh --apps           # main set + the wallpapers of every kiwi app
#   ./install.sh --app kiwi-fox   # main set + one app's wallpapers (repeatable)
#   ./install.sh --uninstall [--system]
#
# Every wallpaper is a dark/light pair. GNOME and KDE Plasma (6+) get both
# variants registered, so the wallpaper follows the system dark/light style.
# Other desktops: just pick a file from the backgrounds folder.
set -euo pipefail

cd "$(dirname "$0")"
SCOPE=user
ACTION=install
APPS=()
ALL_APPS=0
while (($#)); do
    case "$1" in
        --system) SCOPE=system ;;
        --uninstall) ACTION=uninstall ;;
        --apps) ALL_APPS=1 ;;
        --app) shift; APPS+=("${1:?--app needs an icon id, e.g. kiwi-fox}") ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 1 ;;
    esac
    shift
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
    [network-mesh-rainbow-crimson]="Kiwi Network Mesh Rainbow Crimson"
    [network-mesh-rainbow-ember]="Kiwi Network Mesh Rainbow Ember"
    [network-mesh-rainbow-honey]="Kiwi Network Mesh Rainbow Honey"
    [network-mesh-rainbow-forest]="Kiwi Network Mesh Rainbow Forest"
    [network-mesh-rainbow-teal]="Kiwi Network Mesh Rainbow Teal"
    [network-mesh-rainbow-ocean]="Kiwi Network Mesh Rainbow Ocean"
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
    [soft-kiwi-slice-ember]="Soft Kiwi Slice Ember"
    [soft-kiwi-slice-kiwi]="Soft Kiwi Slice Kiwi"
    [soft-kiwi-slice-violet]="Soft Kiwi Slice Violet"
    [soft-kiwi-slice-teal]="Soft Kiwi Slice Teal"
    [soft-kiwi-slice-rose]="Soft Kiwi Slice Rose"
    [soft-kiwi-slice-honey]="Soft Kiwi Slice Honey"
    [soft-kiwi-duo]="Soft Kiwi Duo"
    [soft-kiwi-scatter]="Soft Kiwi Scatter"
    [soft-kiwi-hills]="Soft Kiwi Hills"
    [soft-kiwi-seeds]="Soft Kiwi Seeds"
)
ORDER=(firebird-lowpoly firebird-line kiwi-slice-violet kiwi-slice-ember
       network-mesh network-mesh-ember network-mesh-forest network-mesh-rose network-mesh-rainbow
       network-mesh-rainbow-crimson network-mesh-rainbow-ember network-mesh-rainbow-honey
       network-mesh-rainbow-forest network-mesh-rainbow-teal network-mesh-rainbow-ocean
       kiwi-spectrum kiwi-wheel
       ripple-violet ripple-ember ripple-teal ripple-crimson ripple-honey ripple-forest ripple-ocean ripple-graphite
       soft-kiwi-slice-ember soft-kiwi-slice-kiwi soft-kiwi-slice-violet soft-kiwi-slice-teal soft-kiwi-slice-rose
       soft-kiwi-slice-honey soft-kiwi-duo soft-kiwi-scatter soft-kiwi-hills soft-kiwi-seeds)

# App wallpapers: apps/<RES>/<icon>-<ripple|mesh>-<dark|light>.png
declare -A APP_LABELS=(
    [kiwi-fox]="kiwi fox" [kiwi-updater]="kiwi updater" [kiwi-killswitch]="kiwi killswitch"
    [kiwi-server]="kiwi server" [kiwi-cli-tools-desktop]="kiwi cli tools" [kiwi-pentesting]="kiwi pentesting"
    [kiwi-proxy]="kiwi proxy" [kiwi-os]="kiwiOS" [kiwi-app]="kiwi app" [kiwi-mail]="kiwi mail"
    [kiwi-plugin]="kiwi plugin" [ensconce]="ensconce"
)
if ((ALL_APPS)); then
    for f in apps/"$RES"/*-ripple-dark.png; do APPS+=("$(basename "$f" -ripple-dark.png)"); done
fi
FILES=("$RES"/*.png)
for app in ${APPS[@]+"${APPS[@]}"}; do
    [[ -e apps/$RES/$app-ripple-dark.png ]] || { echo "no wallpapers for app '$app' (see apps/$RES/)" >&2; exit 1; }
    label=${APP_LABELS[$app]:-$app}
    for design in ripple mesh; do
        ORDER+=("$app-$design")
        NAMES[$app-$design]="$label · ${design^}"
        FILES+=(apps/"$RES"/"$app-$design"-{dark,light}.png)
    done
done

kde_dir() { echo "$KDE/Phoenix-${1}"; }

if [[ $ACTION == uninstall ]]; then
    rm -rf "$BG" "$GNOME_XML" "$KDE"/Phoenix-*
    echo "removed phoenix wallpapers from $SHARE"
    exit 0
fi

# 1. the images
install -d "$BG"
install -m644 "${FILES[@]}" "$BG/"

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
