#!/usr/bin/env bash
# PhoneLink – instalacja / aktualizacja (bez sudo). Uruchom: ./install.sh
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$DIR/venv/bin/python"
APP="$DIR/phonelink.py"

echo "==> venv i zależności"
if [[ ! -x "$PY" ]]; then
  python3 -m venv --system-site-packages "$DIR/venv"
fi
"$DIR/venv/bin/pip" install -q --disable-pip-version-check -r "$DIR/requirements.txt"
"$PY" -m py_compile "$APP"

echo "==> menu, autostart, linki tel:/sms:, KRunner"
mkdir -p ~/.local/share/applications ~/.config/autostart \
         ~/.local/share/krunner/dbusplugins ~/.local/share/dbus-1/services

cat > ~/.local/share/applications/phonelink.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=PhoneLink
GenericName=Telefon
Comment=Dzwonienie i SMS-y przez telefon
Exec=$PY $APP --show %u
Icon=call-start
Categories=Network;Telephony;
MimeType=x-scheme-handler/tel;x-scheme-handler/callto;x-scheme-handler/sms;x-scheme-handler/smsto;
StartupNotify=false
DESKTOP

cat > ~/.config/autostart/phonelink.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=PhoneLink
Exec=$PY $APP
Icon=call-start
X-KDE-autostart-phase=2
DESKTOP

cat > ~/.local/share/dbus-1/services/org.kde.phonelink.service <<DESKTOP
[D-BUS Service]
Name=org.kde.phonelink
Exec=$PY $APP
DESKTOP

cat > ~/.local/share/krunner/dbusplugins/phonelink.desktop <<'DESKTOP'
[Desktop Entry]
Name=PhoneLink
Comment=Dzwoń i wysyłaj SMS-y do kontaktów z telefonu
Type=Service
Icon=call-start
X-KDE-ServiceTypes=Plasma/Runner
X-KDE-PluginInfo-Name=phonelink
X-KDE-PluginInfo-Version=2.0
X-KDE-PluginInfo-License=MIT
X-KDE-PluginInfo-EnabledByDefault=true
X-Plasma-API-Minimum-Version=2.0
X-Plasma-API=DBus
X-Plasma-DBusRunner-Service=org.kde.phonelink
X-Plasma-DBusRunner-Path=/runner
X-Plasma-Request-Actions-Once=true
DESKTOP

update-desktop-database ~/.local/share/applications 2>/dev/null || true
xdg-mime default phonelink.desktop x-scheme-handler/tel x-scheme-handler/callto \
  x-scheme-handler/sms x-scheme-handler/smsto 2>/dev/null || true

if command -v kwriteconfig6 >/dev/null; then
  echo "==> reguła KWina (okno rozmowy na wierzchu)"
  RULES=$(kreadconfig6 --file kwinrulesrc --group General --key rules)
  if [[ ",$RULES," != *",phonelink-call,"* ]]; then
    COUNT=$(kreadconfig6 --file kwinrulesrc --group General --key count)
    kwriteconfig6 --file kwinrulesrc --group General --key rules "${RULES:+$RULES,}phonelink-call"
    kwriteconfig6 --file kwinrulesrc --group General --key count $(( ${COUNT:-0} + 1 ))
  fi
  G=(--file kwinrulesrc --group phonelink-call)
  kwriteconfig6 "${G[@]}" --key Description "PhoneLink – okno rozmowy na wierzchu"
  kwriteconfig6 "${G[@]}" --key wmclass phonelink
  kwriteconfig6 "${G[@]}" --key wmclassmatch 1
  kwriteconfig6 "${G[@]}" --key title rozmowa
  kwriteconfig6 "${G[@]}" --key titlematch 2
  kwriteconfig6 "${G[@]}" --key above true
  kwriteconfig6 "${G[@]}" --key aboverule 2
  kwriteconfig6 "${G[@]}" --key fsplevel 0
  kwriteconfig6 "${G[@]}" --key fsplevelrule 2
  busctl --user call org.kde.KWin /KWin org.kde.KWin reconfigure >/dev/null 2>&1 || true
fi

if [[ "${1:-}" != "--no-restart" ]]; then
  echo "==> restart PhoneLinka i KRunnera"
  pkill -f "$APP" 2>/dev/null || true
  sleep 1
  kquitapp6 krunner >/dev/null 2>&1 || true
  nohup "$PY" "$APP" >/dev/null 2>&1 &
  disown
fi
echo "Gotowe."
