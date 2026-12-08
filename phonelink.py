#!/usr/bin/env python3
"""PhoneLink 2 - dzwonienie i SMS-y z telefonu z poziomu KDE.

Rozmowy: PipeWire Telephony (Bluetooth HFP).  Kontakty i SMS: KDE Connect.
Wtyczka KRunnera: org.kde.phonelink /runner (org.kde.krunner1).

  phonelink.py              -> tray
  phonelink.py tel:+48...   -> klawiatura z numerem
  phonelink.py sms:+48...   -> okno SMS
  phonelink.py --show       -> główne okno
"""
import asyncio
import base64
import shutil
import hashlib
import json
import os
import quopri
import re
import sys
import time
import unicodedata
import urllib.parse
from pathlib import Path

import qasync
from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method
from PySide6.QtCore import QEvent, QObject, QProcess, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit,
    QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QSystemTrayIcon,
    QVBoxLayout, QWidget,
)

SERVICE = "org.pipewire.Telephony"
ROOT = "/org/pipewire/Telephony"
AG_IF = "org.pipewire.Telephony.AudioGateway1"
CALL_IF = "org.pipewire.Telephony.Call1"
OM_IF = "org.freedesktop.DBus.ObjectManager"
RUNNER_NAME = "org.kde.phonelink"
SOCKET_NAME = f"phonelink-{os.getuid()}"
DEMO = False
VCARD_DIR = Path.home() / ".local/share/kpeoplevcard"
DATA_DIR = Path.home() / ".local/share/phonelink"
HISTORY_FILE = DATA_DIR / "history.json"
TRANSPORT_IF = "org.pipewire.Telephony.AudioGatewayTransport1"
KDC = "org.kde.kdeconnect"
CONV_IF = "org.kde.kdeconnect.device.conversations"
HFP_AG_UUID = "0000111f-0000-1000-8000-00805f9b34fb"
STATE_FILE = DATA_DIR / "state.json"
SCRCPY_LOG = DATA_DIR / "scrcpy.log"

STATE_PL = {
    "incoming": "Połączenie przychodzące",
    "waiting": "Połączenie oczekujące",
    "dialing": "Wybieranie…",
    "alerting": "Dzwoni…",
    "active": "Rozmowa",
    "held": "Wstrzymane",
    "disconnected": "Zakończone",
}

# ---------------------------------------------------------------- wygląd
C = {
    "bg": "#1b1e24", "surface": "#23272f", "surface2": "#2c313b", "hover": "#323845",
    "border": "#363c48", "text": "#e9ebef", "muted": "#98a0ad", "accent": "#3daee9",
    "green": "#27ae60", "green_h": "#2ecc71", "red": "#da4453", "red_h": "#e5596a",
}

QSS = f"""
* {{ color: {C['text']}; font-size: 10.5pt; }}
QWidget#root, QDialog {{ background: {C['bg']}; }}
QLabel#muted {{ color: {C['muted']}; }}
QLabel#title {{ font-size: 15pt; font-weight: 600; }}
QLabel#bigname {{ font-size: 17pt; font-weight: 600; }}
QLabel#state {{ color: {C['muted']}; font-size: 11pt; }}
QLabel#pill {{ background: {C['surface2']}; border-radius: 11px; padding: 3px 10px; color: {C['muted']}; font-size: 9.5pt; }}
QLineEdit {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 10px;
             padding: 9px 12px; selection-background-color: {C['accent']}; }}
QLineEdit:focus {{ border-color: {C['accent']}; }}
QLineEdit#dialnum {{ font-size: 20pt; font-weight: 600; border: none; background: transparent; }}
QPlainTextEdit {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 10px; padding: 8px; }}
QPlainTextEdit:focus {{ border-color: {C['accent']}; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {C['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QPushButton {{ background: {C['surface2']}; border: none; border-radius: 10px; padding: 8px 14px; }}
QPushButton:hover {{ background: {C['hover']}; }}
QPushButton:checked {{ background: {C['accent']}; color: white; }}
QPushButton#tab {{ background: transparent; border-radius: 9px; padding: 7px 12px; color: {C['muted']}; font-weight: 600; }}
QPushButton#tab:hover {{ background: {C['surface2']}; color: {C['text']}; }}
QPushButton#tab:checked {{ background: {C['surface2']}; color: {C['text']}; }}
QPushButton#key {{ background: {C['surface']}; border-radius: 30px; font-size: 16pt; min-width: 60px; min-height: 60px; max-width: 60px; max-height: 60px; padding: 0; }}
QPushButton#key:hover {{ background: {C['hover']}; }}
QPushButton#key:pressed {{ background: {C['border']}; }}
QPushButton#green {{ background: {C['green']}; color: white; font-weight: 600; }}
QPushButton#green:hover {{ background: {C['green_h']}; }}
QPushButton#red {{ background: {C['red']}; color: white; font-weight: 600; }}
QPushButton#red:hover {{ background: {C['red_h']}; }}
QPushButton#accent {{ background: {C['accent']}; color: white; font-weight: 600; }}
QPushButton#accent:disabled {{ background: {C['surface2']}; color: {C['muted']}; }}
QPushButton#accent[busy="true"]:disabled {{ background: {C['accent']}; color: white; }}
QPushButton#round {{ border-radius: 28px; min-width: 56px; min-height: 56px; max-width: 56px; max-height: 56px; padding: 0; }}
QPushButton#ghost {{ background: transparent; color: {C['muted']}; }}
QPushButton#ghost:hover {{ color: {C['text']}; background: {C['surface2']}; }}
QFrame#sep {{ background: {C['border']}; max-height: 1px; min-height: 1px; border: none; }}
QMenu {{ background: {C['surface']}; border: 1px solid {C['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {C['hover']}; }}
"""

AVATAR_COLORS = ["#e67e22", "#9b59b6", "#3498db", "#1abc9c", "#e74c3c", "#16a085",
                 "#d35400", "#8e44ad", "#2980b9", "#27ae60", "#c0392b", "#f39c12"]


def icon(*names):
    for n in names:
        ic = QIcon.fromTheme(n)
        if not ic.isNull():
            return ic
    return QIcon()


SVG_PATHS = {
    "call": "M6.62 10.79c1.44 2.83 3.76 5.14 6.59 6.59l2.2-2.2c.27-.27.67-.36 1.02-.24 1.12.37 2.33.57 3.57.57.55 0 1 .45 1 1V20c0 .55-.45 1-1 1-9.39 0-17-7.61-17-17 0-.55.45-1 1-1h3.5c.55 0 1 .45 1 1 0 1.25.2 2.45.57 3.57.11.35.03.74-.25 1.02l-2.2 2.2z",
    "sms": "M20 2H4c-1.1 0-1.99.9-1.99 2L2 22l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zM6 9h12v2H6V9zm8 5H6v-2h8v2zm4-6H6V6h12v2z",
    "mic": "M12 14c1.66 0 2.99-1.34 2.99-3L15 5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm5.3-3c0 3-2.54 5.1-5.3 5.1S6.7 14 6.7 11H5c0 3.41 2.72 6.23 6 6.72V21h2v-3.28c3.28-.48 6-3.3 6-6.72h-1.7z",
    "backspace": "M22 3H7c-.69 0-1.23.35-1.59.88L0 12l5.41 8.11c.36.53.9.89 1.59.89h15c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-3 12.59L17.59 17 14 13.41 10.41 17 9 15.59 12.59 12 9 8.41 10.41 7 14 10.59 17.59 7 19 8.41 15.41 12 19 15.59z",
    "search": "M15.5 14h-.79l-.28-.27C15.41 12.59 16 11.11 16 9.5 16 5.91 13.09 3 9.5 3S3 5.91 3 9.5 5.91 16 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z",
    "send": "M2.01 21L23 12 2.01 3 2 10l15 2-15 2z",
    "speaker": "M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z",
    "phone_dev": "M17 1.01L7 1c-1.1 0-2 .9-2 2v18c0 1.1.9 2 2 2h10c1.1 0 2-.9 2-2V3c0-1.1-.9-1.99-2-1.99zM17 19H7V5h10v14z",
    "laptop": "M20 18c1.1 0 1.99-.9 1.99-2L22 6c0-1.1-.9-2-2-2H4c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2H0v2h24v-2h-4zM4 6h16v10H4V6z",
}
_SVG_CACHE = {}


def svg_icon(name, color="#ffffff", rotate=0):
    key = (name, color, rotate)
    if key in _SVG_CACHE:
        return _SVG_CACHE[key]
    if name == "dialpad":
        dots = "".join(f'<circle cx="{x}" cy="{y}" r="2"/>' for y in (4, 10, 16) for x in (6, 12, 18))
        body = dots + '<circle cx="12" cy="22" r="2"/>'
    else:
        body = f'<path d="{SVG_PATHS[name]}"/>'
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="64" height="64">'
           f'<g fill="{color}" transform="rotate({rotate} 12 12)">{body}</g></svg>')
    pm = QPixmap()
    if not pm.loadFromData(svg.encode(), "SVG"):
        ic = icon({"call": "call-start", "sms": "mail-message-new", "mic": "microphone-sensitivity-muted",
                   "backspace": "edit-clear", "search": "edit-find", "send": "document-send",
                   "dialpad": "input-dialpad"}.get(name, name))
    else:
        ic = QIcon(pm)
    _SVG_CACHE[key] = ic
    return ic


def initials(name: str) -> str:
    words = [w for w in re.split(r"\s+", name.strip()) if w and w[0].isalnum()]
    if not words:
        return "#"
    if not words[0][0].isalpha():
        return "#"
    if len(words) == 1:
        return words[0][:1].upper()
    return (words[0][0] + words[-1][0]).upper()


def avatar_color(key: str) -> QColor:
    h = int(hashlib.md5(key.encode()).hexdigest(), 16)
    return QColor(AVATAR_COLORS[h % len(AVATAR_COLORS)])


def paint_avatar(p: QPainter, rect: QRect, name: str, key: str):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(avatar_color(key or name))
    p.drawEllipse(rect)
    f = QFont(p.font())
    f.setBold(True)
    f.setPixelSize(int(rect.height() * 0.4))
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(rect, Qt.AlignCenter, initials(name))
    p.restore()


def avatar_pixmap(name: str, key: str, size: int) -> QPixmap:
    dpr = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint_avatar(p, QRect(0, 0, size, size), name, key)
    p.end()
    return pm


# ---------------------------------------------------------------- kontakty
def num_key(number: str) -> str:
    return re.sub(r"\D", "", number or "")[-9:]


def clean_number(number: str) -> str:
    return re.sub(r"[^\d+*#]", "", number or "")


def fold(s: str) -> str:
    s = (s or "").lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _logical_lines(text):
    out, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        line = lines[i]
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
            i += 1
            continue
        while ("QUOTED-PRINTABLE" in line.split(":", 1)[0].upper()
               and line.endswith("=") and i + 1 < len(lines)):
            i += 1
            line = line[:-1] + lines[i].lstrip()
        out.append(line)
        i += 1
    return out


def _decode(params, val):
    if "QUOTED-PRINTABLE" in params.upper():
        cs = re.search(r"CHARSET=([^;:]+)", params, re.I)
        raw = quopri.decodestring(val.encode("latin-1", errors="ignore"))
        try:
            val = raw.decode(cs.group(1) if cs else "utf-8", errors="replace")
        except LookupError:
            val = raw.decode("utf-8", errors="replace")
    return val.replace("\\,", ",").replace("\\;", ";").strip()


def load_contacts():
    """Kontakty z KDE Connect (vCard 2.1/3.0/4.0) -> lista dict(name, number, key, fold)."""
    out, seen = [], set()
    if not VCARD_DIR.exists():
        return out
    for f in VCARD_DIR.rglob("*.vcf"):
        try:
            text = f.read_text(errors="ignore")
        except OSError:
            continue
        for card in text.split("BEGIN:VCARD")[1:]:
            fn, n, tels = "", "", []
            for line in _logical_lines(card):
                key, sep, val = line.partition(":")
                if not sep:
                    continue
                parts = key.split(";")
                k = parts[0].split(".")[-1].upper()
                params = ";".join(parts[1:])
                if k == "FN":
                    fn = _decode(params, val)
                elif k == "N" and not n:
                    bits = [b.strip() for b in _decode(params, val).split(";")]
                    n = " ".join(b for b in (bits[1:2] + bits[:1]) if b)
                elif k == "TEL" and val.strip():
                    tels.append(re.sub(r"^tel:", "", val.strip(), flags=re.I))
            name = fn or n
            for t in tels:
                ident = (name, num_key(t) or t)
                if ident in seen:
                    continue
                seen.add(ident)
                out.append({"name": name or t, "number": t, "key": num_key(t),
                            "fold": fold(name or t), "has_name": bool(name)})
    out.sort(key=lambda c: (not c["has_name"], not c["name"][:1].isalpha(), fold(c["name"])))
    return out


def parse_uri(arg: str):
    """tel:/callto:/sms: -> (rodzaj, numer)."""
    arg = urllib.parse.unquote(arg.strip())
    kind = "sms" if re.match(r"^(sms|smsto):", arg, re.I) else "tel"
    arg = re.sub(r"^(tel|callto|sip|sms|smsto):(//)?", "", arg, flags=re.I)
    arg = arg.split(";")[0].split("?")[0]
    return kind, clean_number(arg)


# ---------------------------------------------------------------- historia
class History:
    def __init__(self):
        self.items = []
        try:
            self.items = json.loads(HISTORY_FILE.read_text())
        except Exception:
            self.items = []

    def add(self, entry):
        self.items.insert(0, entry)
        del self.items[300:]
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp = HISTORY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.items, ensure_ascii=False, indent=1))
            tmp.replace(HISTORY_FILE)
        except OSError:
            pass


# ---------------------------------------------------------------- D-Bus telefonia
class Telephony(QObject):
    changed = Signal()
    incoming = Signal(str)
    ended = Signal(dict)
    error = Signal(str)
    notif = Signal(str, list)
    sms = Signal(str, list)

    def __init__(self):
        super().__init__()
        self.bus = None
        self.sysbus = None
        self.ags = []
        self.phone_name = ""
        self.address = ""
        self.transport = {}
        self.calls = {}
        self.active_since = {}
        self.meta = {}  # path -> {dir, answered, number, start}
        self._refreshing = False
        self._again = False

    async def start(self):
        self.bus = await MessageBus(bus_type=BusType.SESSION).connect()
        self.bus.add_message_handler(self._on_message)
        for rule in (
            f"type='signal',sender='{SERVICE}'",
            f"type='signal',interface='org.freedesktop.DBus',member='NameOwnerChanged',arg0='{SERVICE}'",
            "type='signal',interface='org.freedesktop.Notifications',member='ActionInvoked'",
            "type='signal',interface='org.freedesktop.Notifications',member='NotificationClosed'",
            "type='signal',interface='org.freedesktop.Notifications',member='NotificationReplied'",
            f"type='signal',interface='{CONV_IF}'",
        ):
            await self.call("org.freedesktop.DBus", "/org/freedesktop/DBus",
                            "org.freedesktop.DBus", "AddMatch", "s", [rule])
        try:
            self.sysbus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        except Exception:
            self.sysbus = None
        await self.refresh()

    async def call(self, dest, path, iface, member, sig="", body=None, bus=None):
        reply = await (bus or self.bus).call(Message(
            destination=dest, path=path, interface=iface, member=member,
            signature=sig, body=body or []))
        if reply.message_type == MessageType.ERROR:
            detail = reply.body[0] if reply.body else ""
            raise RuntimeError(f"{reply.error_name} {detail}".strip())
        return reply.body

    def _on_message(self, msg):
        if msg.message_type == MessageType.SIGNAL and msg.interface == "org.freedesktop.Notifications":
            self.notif.emit(msg.member, list(msg.body))
            return None
        if msg.message_type == MessageType.SIGNAL and msg.interface == CONV_IF:
            self.sms.emit(msg.member, list(msg.body))
            return None
        if msg.message_type == MessageType.SIGNAL and (
            (msg.path or "").startswith(ROOT) or msg.member == "NameOwnerChanged"
        ):
            asyncio.ensure_future(self.refresh())
        return None

    async def refresh(self):
        if not self.bus:
            return
        if self._refreshing:
            self._again = True
            return
        self._refreshing = True
        try:
            while True:
                self._again = False
                await self._refresh_once()
                if not self._again:
                    break
        finally:
            self._refreshing = False

    async def _phone_name(self, ag):
        if not self.sysbus:
            return ""
        try:
            addr = (await self.call(SERVICE, ag, "org.freedesktop.DBus.Properties", "Get",
                                    "ss", [AG_IF, "Address"]))[0].value
            objs = (await self.call("org.bluez", "/", OM_IF, "GetManagedObjects", bus=self.sysbus))[0]
            for ifs in objs.values():
                dev = ifs.get("org.bluez.Device1")
                if dev and dev.get("Address") and dev["Address"].value.upper() == addr.upper():
                    return (dev.get("Alias") or dev.get("Name")).value
        except Exception:
            pass
        return ""

    async def _refresh_once(self):
        try:
            objs = (await self.call(SERVICE, ROOT, OM_IF, "GetManagedObjects"))[0]
        except Exception:
            objs = {}
        ags = sorted(p for p, ifs in objs.items() if AG_IF in ifs)
        if ags:
            ag_ifs = objs[ags[0]]
            addr = ag_ifs.get(AG_IF, {}).get("Address")
            self.address = addr.value if addr else ""
            self.transport = {k: v.value for k, v in ag_ifs.get(TRANSPORT_IF, {}).items()}
        else:
            self.address, self.transport = "", {}
        calls = {}
        for ag in ags:
            try:
                sub = (await self.call(SERVICE, ag, OM_IF, "GetManagedObjects"))[0]
            except Exception:
                continue
            for p, ifs in sub.items():
                if CALL_IF in ifs:
                    calls[p] = {k: v.value for k, v in ifs[CALL_IF].items()}
        if ags and ags != self.ags:
            self.phone_name = await self._phone_name(ags[0]) or self.phone_name
        if not ags:
            self.phone_name = ""

        self._update(ags, calls)

    def _update(self, ags, calls):
        new_incoming = []
        for p, props in calls.items():
            st = props.get("State")
            m = self.meta.setdefault(p, {
                "dir": "in" if st in ("incoming", "waiting") else "out",
                "answered": False, "number": props.get("LineIdentification", ""),
                "start": time.time(),
            })
            if props.get("LineIdentification"):
                m["number"] = props["LineIdentification"]
            old = self.calls.get(p, {}).get("State")
            if st in ("incoming", "waiting") and old != st:
                new_incoming.append(p)
            if st == "active":
                m["answered"] = True
                self.active_since.setdefault(p, time.time())

        for p in list(self.meta):
            if p not in calls:
                m = self.meta.pop(p)
                since = self.active_since.pop(p, None)
                self.ended.emit({
                    "number": m["number"], "dir": m["dir"], "ts": int(m["start"]),
                    "missed": m["dir"] == "in" and not m["answered"],
                    "duration": int(time.time() - since) if since else 0,
                })

        self.ags, self.calls = ags, calls
        self.changed.emit()
        for p in new_incoming:
            self.incoming.emit(p)

    def run(self, coro):
        async def wrap():
            try:
                await coro
            except Exception as e:  # noqa: BLE001
                self.error.emit(str(e))
            await self.refresh()
        asyncio.ensure_future(wrap())

    def primary_call(self):
        order = {"incoming": 0, "waiting": 1, "active": 2, "dialing": 3, "alerting": 3, "held": 4}
        if not self.calls:
            return None
        return min(self.calls, key=lambda p: order.get(self.calls[p].get("State"), 9))

    async def dial(self, number):
        if not self.ags:
            raise RuntimeError("Telefon nie jest połączony przez Bluetooth (HFP)")
        await self.call(SERVICE, self.ags[0], AG_IF, "Dial", "s", [number])

    async def answer(self, path):
        await self.call(SERVICE, path, CALL_IF, "Answer")

    async def hangup(self, path):
        try:
            await self.call(SERVICE, path, CALL_IF, "Hangup")
        except Exception:
            await self.call(SERVICE, path.rsplit("/", 1)[0], AG_IF, "HangupAll")

    async def hangup_all(self):
        for ag in self.ags:
            await self.call(SERVICE, ag, AG_IF, "HangupAll")

    async def set_reject_sco(self, on):
        if self.ags:
            await self.call(SERVICE, self.ags[0], "org.freedesktop.DBus.Properties", "Set", "ssv",
                            [TRANSPORT_IF, "RejectSCO", Variant("b", bool(on))])

    async def audio_to_phone(self):
        await self.set_reject_sco(True)

    async def audio_to_pc(self):
        await self.set_reject_sco(False)
        if self.ags:
            await self.call(SERVICE, self.ags[0], TRANSPORT_IF, "Activate")

    async def tones(self, digits):
        if self.ags:
            await self.call(SERVICE, self.ags[0], AG_IF, "SendTones", "s", [digits])

    async def find_phone_device(self, prefer=""):
        objs = (await self.call("org.bluez", "/", OM_IF, "GetManagedObjects", bus=self.sysbus))[0]
        cands = []
        for path, ifs in objs.items():
            d = ifs.get("org.bluez.Device1")
            if not d or not (d.get("Paired") and d["Paired"].value):
                continue
            uuids = [u.lower() for u in (d["UUIDs"].value if "UUIDs" in d else [])]
            if HFP_AG_UUID not in uuids:
                continue
            addr = d["Address"].value
            name = (d.get("Alias") or d.get("Name") or d["Address"]).value
            cands.append((addr.upper() != (prefer or "").upper(), path, addr, name))
        cands.sort()
        return cands[0][1:] if cands else None

    async def connect_phone(self, prefer=""):
        if not self.sysbus:
            raise RuntimeError("Brak dostępu do Bluetooth (systemowy D-Bus)")
        dev = await self.find_phone_device(prefer)
        if not dev:
            raise RuntimeError("Nie znaleziono sparowanego telefonu z profilem rozmów (HFP)")
        path, addr, name = dev
        try:
            await self.call("org.bluez", path, "org.bluez.Device1", "ConnectProfile", "s",
                            [HFP_AG_UUID], bus=self.sysbus)
        except RuntimeError as e:
            if "AlreadyConnected" not in str(e) and "InProgress" not in str(e):
                await self.call("org.bluez", path, "org.bluez.Device1", "Connect", bus=self.sysbus)
        return name

    async def sync_contacts(self):
        base = "/modules/kdeconnect/devices"
        try:
            xml = (await self.call("org.kde.kdeconnect", base,
                                   "org.freedesktop.DBus.Introspectable", "Introspect"))[0]
        except Exception:
            return
        for dev in re.findall(r"<node name=[\x22]([^\x22]+)", xml):
            try:
                await self.call("org.kde.kdeconnect", f"{base}/{dev}/contacts",
                                "org.kde.kdeconnect.device.contacts", "synchronizeRemoteWithLocal")
            except Exception:
                pass


async def run_cmd(*args):
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


async def send_sms(number, text):
    rc, out, err = await run_cmd("kdeconnect-cli", "-a", "--id-only")
    ids = [l.strip() for l in out.splitlines() if l.strip()]
    if rc != 0 or not ids:
        raise RuntimeError("KDE Connect nie widzi telefonu")
    rc, out, err = await run_cmd("kdeconnect-cli", "-d", ids[0], "--destination", number, "--send-sms", text)
    if rc != 0:
        raise RuntimeError((err or out).strip() or f"kdeconnect-cli zwrócił {rc}")


async def set_mic_mute(on: bool):
    await run_cmd("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "1" if on else "0")


async def pactl_json(what):
    rc, out, err = await run_cmd("pactl", "-f", "json", "list", what)
    if rc != 0:
        raise RuntimeError(err.strip() or "pactl nie działa")
    return json.loads(out or "[]")


async def audio_state(addr):
    """-> (wyjścia, mikrofony, strumienie rozmowy do kompa, strumienie z kompa do telefonu, domyślne)."""
    au = (addr or "??").replace(":", "_").upper()

    def is_phone(o):
        pr = o.get("properties", {})
        return au in str(pr.get("node.name", "")).upper() or au in str(o.get("name", "")).upper() \
            or str(pr.get("api.bluez5.address", "")).upper() == (addr or "??").upper()

    sinks = [x for x in await pactl_json("sinks") if not is_phone(x)]
    sources = [x for x in await pactl_json("sources") if not is_phone(x)
               and not x.get("name", "").endswith(".monitor")
               and x.get("properties", {}).get("device.class") != "monitor"]
    call_in = [x for x in await pactl_json("sink-inputs") if is_phone(x)]
    call_out = [x for x in await pactl_json("source-outputs") if is_phone(x)]
    _, dsink, _ = await run_cmd("pactl", "get-default-sink")
    _, dsrc, _ = await run_cmd("pactl", "get-default-source")
    return sinks, sources, call_in, call_out, (dsink.strip(), dsrc.strip())


def current_device(items, streams, key, default_name):
    if streams:
        idx = streams[0].get(key)
        for it in items:
            if it.get("index") == idx:
                return it
    for it in items:
        if it.get("name") == default_name:
            return it
    return None


async def move_call_audio(kind, target, addr):
    sinks, sources, call_in, call_out, _ = await audio_state(addr)
    if kind == "sink":
        if call_in:
            for o in call_in:
                await run_cmd("pactl", "move-sink-input", str(o["index"]), target)
        else:
            await run_cmd("pactl", "set-default-sink", target)
    else:
        if call_out:
            for o in call_out:
                await run_cmd("pactl", "move-source-output", str(o["index"]), target)
        else:
            await run_cmd("pactl", "set-default-source", target)


# ---------------------------------------------------------------- KRunner
class Runner(ServiceInterface):
    def __init__(self, app):
        super().__init__("org.kde.krunner1")
        self.app = app

    @method()
    def Actions(self) -> "a(sss)":
        return [["call", "Zadzwoń", "call-start"], ["sms", "Wyślij SMS", "mail-message-new"]]

    @method()
    def Match(self, query: "s") -> "a(sssida{sv})":
        try:
            return self.app.runner_matches(query)
        except Exception:
            return []

    @method()
    def Run(self, match_id: "s", action_id: "s"):
        QTimer.singleShot(0, lambda: self.app.runner_run(match_id, action_id))

    @method()
    def Teardown(self):
        pass


# ---------------------------------------------------------------- delegaty list
ROLE_NAME, ROLE_NUM, ROLE_KEY, ROLE_SUB, ROLE_FLAG = (Qt.UserRole + i for i in range(5))


class RowDelegate(QStyledItemDelegate):
    """Wiersz: avatar, nazwa, podpis, przyciski SMS/zadzwoń po prawej."""
    callClicked = Signal(str, str)
    smsClicked = Signal(str, str)

    H = 60
    BTN = 34

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), self.H)

    def _btn_rects(self, r: QRect):
        y = r.top() + (r.height() - self.BTN) // 2
        call = QRect(r.right() - 12 - self.BTN, y, self.BTN, self.BTN)
        sms = QRect(call.left() - 8 - self.BTN, y, self.BTN, self.BTN)
        return sms, call

    def paint(self, p: QPainter, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(4, 2, -4, -2)
        hovered = option.state & QStyle.State_MouseOver
        selected = option.state & QStyle.State_Selected
        if selected or hovered:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["surface2"] if selected else C["surface"]))
            p.drawRoundedRect(r, 10, 10)

        name = index.data(ROLE_NAME) or ""
        num = index.data(ROLE_NUM) or ""
        sub = index.data(ROLE_SUB)
        flag = index.data(ROLE_FLAG) or ""
        av = QRect(r.left() + 10, r.top() + (r.height() - 40) // 2, 40, 40)
        paint_avatar(p, av, name, index.data(ROLE_KEY) or name)

        sms_r, call_r = self._btn_rects(r)
        text_left = av.right() + 12
        text_w = sms_r.left() - 10 - text_left
        f = QFont(option.font)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(C["red"] if flag == "missed" else (C["accent"] if flag == "unread" else C["text"])))
        fm = QFontMetrics(f)
        p.drawText(QRect(text_left, r.top() + 10, text_w, fm.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(name, Qt.ElideRight, text_w))
        f2 = QFont(option.font)
        f2.setPointSizeF(option.font.pointSizeF() * 0.9)
        p.setFont(f2)
        p.setPen(QColor(C["muted"]))
        fm2 = QFontMetrics(f2)
        p.drawText(QRect(text_left, r.bottom() - 10 - fm2.height(), text_w, fm2.height()),
                   Qt.AlignLeft | Qt.AlignVCenter,
                   fm2.elidedText(sub if sub is not None else num, Qt.ElideRight, text_w))

        for rect, bg, ic in ((sms_r, C["surface2"] if not hovered else C["hover"], svg_icon("sms", C["text"])),
                             (call_r, C["green"], svg_icon("call"))):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(bg))
            p.drawEllipse(rect)
            ic.paint(p, rect.adjusted(9, 9, -9, -9))
        p.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            sms_r, call_r = self._btn_rects(option.rect.adjusted(4, 2, -4, -2))
            pos = event.position().toPoint()
            name, num = index.data(ROLE_NAME) or "", index.data(ROLE_NUM) or ""
            if call_r.contains(pos):
                self.callClicked.emit(num, name)
                self._ate = True
                return True
            if sms_r.contains(pos):
                self.smsClicked.emit(num, name)
                self._ate = True
                return True
        return super().editorEvent(event, model, option, index)


def make_list():
    lst = QListWidget()
    lst.setMouseTracking(True)
    lst.setVerticalScrollMode(QListWidget.ScrollPerPixel)
    lst.setUniformItemSizes(True)
    lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return lst


def sep():
    f = QFrame()
    f.setObjectName("sep")
    return f


# ---------------------------------------------------------------- okno główne
class MainWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setObjectName("root")
        self.setWindowTitle("PhoneLink")
        self.setWindowIcon(icon("call-start") if not icon("call-start").isNull() else svg_icon("call", C["green"]))
        self.resize(460, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        head = QHBoxLayout()
        t = QLabel("PhoneLink")
        t.setObjectName("title")
        self.pill = QLabel()
        self.pill.setObjectName("pill")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(self.pill)
        self.btn_connect = QPushButton("Połącz")
        self.btn_connect.setObjectName("accent")
        self.btn_connect.setStyleSheet("padding: 4px 12px; border-radius: 11px;")
        self.btn_connect.setToolTip("Połącz z telefonem przez Bluetooth")
        self.btn_connect.clicked.connect(app.connect_phone)
        self.btn_screen = QPushButton()
        self.btn_screen.setObjectName("ghost")
        self.btn_screen.setIcon(svg_icon("phone_dev", C["muted"]))
        self.btn_screen.setIconSize(QSize(18, 18))
        self.btn_screen.setToolTip("Pokaż ekran telefonu na komputerze")
        self.btn_screen.clicked.connect(app.mirror_screen)
        head.addWidget(self.btn_connect)
        head.addWidget(self.btn_screen)
        root.addLayout(head)

        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.tab_group = QButtonGroup(self)
        self.stack = QStackedWidget()
        for i, label in ((0, "Kontakty"), (3, "Wiadomości"), (1, "Historia"), (2, "Klawiatura")):
            b = QPushButton(label)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.tab_group.addButton(b, i)
            tabs.addWidget(b)
        tabs.addStretch(1)
        self.tab_group.idClicked.connect(self.set_tab)
        root.addLayout(tabs)
        root.addWidget(self.stack, 1)

        # --- kontakty
        pc = QWidget()
        lc = QVBoxLayout(pc)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Szukaj kontaktu albo wpisz numer…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(svg_icon("search", C["muted"]), QLineEdit.LeadingPosition)
        self.contacts_list = make_list()
        self.empty = QLabel("Brak kontaktów.\nWłącz synchronizację kontaktów w KDE Connect.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)
        lc.addWidget(self.search)
        lc.addWidget(self.contacts_list, 1)
        lc.addWidget(self.empty)
        self.stack.addWidget(pc)

        # --- historia
        ph = QWidget()
        lh = QVBoxLayout(ph)
        lh.setContentsMargins(0, 0, 0, 0)
        self.history_list = make_list()
        self.hist_empty = QLabel("Historia połączeń jest pusta.")
        self.hist_empty.setObjectName("muted")
        self.hist_empty.setAlignment(Qt.AlignCenter)
        lh.addWidget(self.history_list, 1)
        lh.addWidget(self.hist_empty)
        self.stack.addWidget(ph)

        # --- klawiatura
        pk = QWidget()
        lk = QVBoxLayout(pk)
        lk.setContentsMargins(0, 8, 0, 0)
        lk.setSpacing(10)
        nr = QHBoxLayout()
        self.dialnum = QLineEdit()
        self.dialnum.setObjectName("dialnum")
        self.dialnum.setAlignment(Qt.AlignCenter)
        self.dialnum.setPlaceholderText("Numer")
        bs = QPushButton()
        bs.setObjectName("ghost")
        bs.setIcon(svg_icon("backspace", C["muted"]))
        bs.setIconSize(QSize(22, 22))
        bs.clicked.connect(lambda: self.dialnum.backspace())
        nr.addSpacing(40)
        nr.addWidget(self.dialnum, 1)
        nr.addWidget(bs)
        lk.addLayout(nr)
        self.dial_hint = QLabel("")
        self.dial_hint.setObjectName("muted")
        self.dial_hint.setAlignment(Qt.AlignCenter)
        lk.addWidget(self.dial_hint)
        grid = QGridLayout()
        grid.setSpacing(14)
        for i, (k, sub) in enumerate(zip("123456789*0#", ["", "ABC", "DEF", "GHI", "JKL", "MNO", "PQRS",
                                                             "TUV", "WXYZ", "", "+", ""])):
            b = QPushButton(k if not sub else f"{k}\n{sub}")
            b.setObjectName("key")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=k: self.dialnum.insert(k))
            if k == "0":
                b.setToolTip("Prawy klik: +")
                b.setContextMenuPolicy(Qt.CustomContextMenu)
                b.customContextMenuRequested.connect(lambda *_: self.dialnum.insert("+"))
            grid.addWidget(b, i // 3, i % 3, Qt.AlignCenter)
        gw = QWidget()
        gw.setLayout(grid)
        lk.addWidget(gw, 0, Qt.AlignHCenter)
        br = QHBoxLayout()
        self.dial_sms = QPushButton()
        self.dial_sms.setObjectName("round")
        self.dial_sms.setIcon(svg_icon("sms", C["text"]))
        self.dial_sms.setIconSize(QSize(22, 22))
        self.dial_sms.setToolTip("Wyślij SMS")
        dial_call = QPushButton()
        dial_call.setObjectName("green")
        dial_call.setStyleSheet("border-radius: 32px; min-width: 64px; min-height: 64px; max-width: 64px; max-height: 64px; padding: 0;")
        dial_call.setIcon(svg_icon("call"))
        dial_call.setIconSize(QSize(28, 28))
        dial_call.setToolTip("Zadzwoń")
        br.addStretch(1)
        br.addWidget(self.dial_sms)
        br.addSpacing(24)
        br.addWidget(dial_call)
        br.addSpacing(24 + 56)
        br.addStretch(1)
        lk.addLayout(br)
        lk.addStretch(1)
        self.stack.addWidget(pk)

        # --- wiadomości
        self.messages = MessagesPage(app)
        self.stack.addWidget(self.messages)

        # delegaty
        self.delegate = RowDelegate(self)
        self.contacts_list.setItemDelegate(self.delegate)
        self.history_list.setItemDelegate(self.delegate)
        self.delegate.callClicked.connect(lambda n, _: app.dial(n))
        self.delegate.smsClicked.connect(lambda n, name: app.open_sms(n, name))
        self.contacts_list.itemActivated.connect(lambda it: app.dial(it.data(ROLE_NUM)))
        self.history_list.itemActivated.connect(lambda it: app.dial(it.data(ROLE_NUM)))

        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.search_enter)
        self.dialnum.textChanged.connect(self.update_hint)
        self.dialnum.returnPressed.connect(self.dial_from_pad)
        dial_call.clicked.connect(self.dial_from_pad)
        self.dial_sms.clicked.connect(lambda: self.dialnum.text().strip() and
                                      app.open_sms(clean_number(self.dialnum.text()), ""))

        self.tab_group.button(0).setChecked(True)
        self.update_status()

    # --- zakładki
    def set_tab(self, i):
        self.tab_group.button(i).setChecked(True)
        self.stack.setCurrentIndex(i)
        if i == 0:
            self.search.setFocus()
        elif i == 1:
            self.fill_history()
            self.app.clear_missed()
        elif i == 3:
            self.messages.activate()
        else:
            self.dialnum.setFocus()

    def keyPressEvent(self, e):
        if self.stack.currentIndex() == 2 and e.text() and e.text() in "0123456789*#+":
            if not self.dialnum.hasFocus():
                self.dialnum.insert(e.text())
                return
        if e.key() == Qt.Key_Escape:
            if self.stack.currentIndex() == 3 and self.messages.in_chat():
                self.messages.back()
                return
            self.hide()
            return
        super().keyPressEvent(e)

    # --- kontakty
    def filter(self, text=None):
        text = self.search.text() if text is None else text
        self.contacts_list.clear()
        q = fold(text.strip())
        qd = re.sub(r"\D", "", q)
        n = 0
        for c in self.app.contacts:
            if not q or q in c["fold"] or (qd and len(qd) >= 3 and qd in re.sub(r"\D", "", c["number"])):
                it = QListWidgetItem()
                it.setData(ROLE_NAME, c["name"])
                it.setData(ROLE_NUM, c["number"])
                it.setData(ROLE_KEY, c["key"] or c["name"])
                it.setData(ROLE_SUB, c["number"] if c["has_name"] else "Numer bez nazwy")
                self.contacts_list.addItem(it)
                n += 1
                if n >= 400:
                    break
        if n:
            self.contacts_list.setCurrentRow(0)
        self.empty.setVisible(n == 0)
        if n == 0:
            self.empty.setText("Brak kontaktów.\nWłącz synchronizację kontaktów w KDE Connect."
                               if not self.app.contacts else "Nic nie znaleziono.\nEnter zadzwoni na wpisany numer.")

    def search_enter(self):
        text = self.search.text().strip()
        if re.fullmatch(r"[\d\s+*#()\-]{3,}", text):
            self.app.dial(clean_number(text))
            return
        it = self.contacts_list.currentItem()
        if it:
            self.app.dial(it.data(ROLE_NUM))

    # --- historia
    def fill_history(self):
        self.history_list.clear()
        for e in self.app.history.items:
            name = self.app.name_for(e["number"]) or e["number"] or "Nieznany numer"
            t = time.localtime(e["ts"])
            today = time.localtime()
            when = time.strftime("%H:%M", t) if t[:3] == today[:3] else time.strftime("%d.%m %H:%M", t)
            if e.get("missed"):
                kind = "↙ nieodebrane"
            elif e["dir"] == "in":
                kind = "↙ przychodzące"
            else:
                kind = "↗ wychodzące"
            dur = f" · {e['duration'] // 60}:{e['duration'] % 60:02d}" if e.get("duration") else ""
            it = QListWidgetItem()
            it.setData(ROLE_NAME, name)
            it.setData(ROLE_NUM, e["number"])
            it.setData(ROLE_KEY, num_key(e["number"]) or name)
            it.setData(ROLE_SUB, f"{kind} · {when}{dur}")
            it.setData(ROLE_FLAG, "missed" if e.get("missed") else "")
            self.history_list.addItem(it)
        self.hist_empty.setVisible(self.history_list.count() == 0)

    # --- klawiatura
    def update_hint(self, text):
        name = self.app.name_for(text) if len(re.sub(r"\D", "", text)) >= 9 else ""
        self.dial_hint.setText(name)

    def dial_from_pad(self):
        n = clean_number(self.dialnum.text())
        if n:
            self.app.dial(n)
            self.dialnum.clear()

    def update_status(self):
        tel = self.app.tel
        if tel.ags:
            self.pill.setText("● " + self.app.status_text())
            self.pill.setStyleSheet(f"color: {C['green_h']};")
        else:
            self.pill.setText("● Brak telefonu (BT)")
            self.pill.setStyleSheet(f"color: {C['red_h']};")
        busy = getattr(self.app, "connecting", False)
        self.btn_connect.setVisible(not tel.ags)
        self.btn_connect.setEnabled(not busy)
        self.btn_connect.setProperty("busy", "true" if busy else "false")
        self.btn_connect.style().unpolish(self.btn_connect)
        self.btn_connect.style().polish(self.btn_connect)
        if busy and not tel.ags:
            self.pill.setText("● " + (self.app.connect_step or "Łączenie…"))
            self.pill.setStyleSheet(f"color: {C['accent']};")

    def open_page(self, page=0, number=""):
        if page == 2:
            self.dialnum.setText(number)
        self.set_tab(page)
        if page == 0:
            self.filter()
        self.show()
        self.raise_()
        self.activateWindow()


# ---------------------------------------------------------------- SMS: dane
def parse_msg(v):
    """Struktura KDE Connect (isa(s)xiixixa(xsss)) -> dict."""
    val = v.value if isinstance(v, Variant) else v
    return {
        "event": val[0], "body": val[1] or "", "addresses": [a[0] for a in val[2]],
        "date": int(val[3]), "type": int(val[4]), "read": int(val[5]), "thread": int(val[6]),
        "uid": int(val[7]), "sub": int(val[8]), "attachments": [{"part": int(a[0]), "mime": a[1], "b64": a[2], "uid": a[3]} for a in val[9]],
    }


_THUMBS = {}


def thumb_pixmap(att):
    key = att.get("uid") or str(att.get("part"))
    if key not in _THUMBS:
        pm = QPixmap()
        try:
            if att.get("b64"):
                pm.loadFromData(base64.b64decode(att["b64"]))
        except Exception:
            pm = QPixmap()
        _THUMBS[key] = None if pm.isNull() else pm
    return _THUMBS[key]


def media_attachment(m):
    for a in m["attachments"]:
        if a["mime"].startswith(("image/", "video/")):
            return dict(a, thread=m["thread"])
    return None


def msg_text(m):
    body = m["body"].strip()
    if not body and m["attachments"]:
        mime = m["attachments"][0]["mime"]
        return "📷 Zdjęcie" if mime.startswith("image/") else f"📎 Załącznik ({mime})"
    return body


def fmt_when(ms, short=True):
    t = time.localtime(ms / 1000)
    now = time.localtime()
    if t[:3] == now[:3]:
        return time.strftime("%H:%M", t)
    if short:
        return time.strftime("%d.%m", t) if t[0] == now[0] else time.strftime("%d.%m.%y", t)
    return time.strftime("%d.%m.%Y %H:%M", t)


class SmsStore(QObject):
    changed = Signal()
    thread_changed = Signal(int)
    incoming = Signal(dict)
    attachment = Signal(str, str)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.path = ""
        self.threads = {}   # thread -> ostatnia wiadomość
        self.msgs = {}      # thread -> {uid: wiadomość}
        self.seen = set()
        self.started = int(time.time() * 1000)
        self._requested = False
        self._deb = QTimer()
        self._deb.setSingleShot(True)
        self._deb.setInterval(150)
        self._deb.timeout.connect(self.changed.emit)

    def set_device(self, path):
        if path and path != self.path:
            self.path = path
            asyncio.ensure_future(self.load())

    async def _call(self, member, sig="", body=None):
        if not self.path:
            raise RuntimeError("KDE Connect nie widzi telefonu")
        return await self.app.tel.call(KDC, self.path, CONV_IF, member, sig, body)

    async def load(self):
        try:
            res = (await self._call("activeConversations"))[0]
        except Exception:
            return
        for v in res:
            self._add(parse_msg(v), notify=False)
        if not self._requested:
            self._requested = True
            try:
                await self._call("requestAllConversationThreads")
            except Exception:
                pass
        self.changed.emit()

    def _add(self, m, notify=True):
        t = m["thread"]
        self.msgs.setdefault(t, {})[m["uid"]] = m
        cur = self.threads.get(t)
        if not cur or m["date"] >= cur["date"]:
            self.threads[t] = m
        key = (t, m["uid"])
        if notify and key not in self.seen and m["type"] == 1 and m["date"] > self.started:
            self.incoming.emit(m)
        self.seen.add(key)

    def on_signal(self, member, body):
        if member in ("conversationCreated", "conversationUpdated") and body:
            try:
                m = parse_msg(body[0])
            except Exception:
                return
            self._add(m)
            self._deb.start()
            self.thread_changed.emit(m["thread"])
        elif member == "conversationRemoved" and body:
            self.threads.pop(int(body[0]), None)
            self.msgs.pop(int(body[0]), None)
            self._deb.start()
        elif member == "conversationLoaded" and body:
            self.thread_changed.emit(int(body[0]))
        elif member == "attachmentReceived" and len(body) >= 2:
            self.attachment.emit(str(body[0]), str(body[1]))

    async def request_attachment(self, att):
        await self._call("requestAttachmentFile", "xs", [int(att["part"]), att["uid"]])

    async def open_thread(self, t, count=80):
        await self._call("requestConversation", "xii", [t, 0, count])

    async def reply(self, t, text):
        await self._call("replyToConversation", "xsav", [t, text, []])

    def thread_for(self, number):
        k = num_key(number)
        if not k:
            return None
        for t, m in self.threads.items():
            if len(m["addresses"]) == 1 and num_key(m["addresses"][0]) == k:
                return t
        return None

    def title(self, t):
        m = self.threads.get(t)
        if not m:
            return ""
        return ", ".join(self.app.name_for(a) or a for a in m["addresses"]) or "Nieznany"

    def sorted_threads(self):
        return sorted(self.threads.values(), key=lambda m: -m["date"])


# ---------------------------------------------------------------- SMS: widok
class BubbleDelegate(QStyledItemDelegate):
    PAD = 10
    IMG_W = 240
    IMG_H = 260

    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def _maxw(self):
        return max(160, int(self.view.viewport().width() * 0.75)) - 2 * self.PAD

    def _metrics(self, option, index):
        fm = QFontMetrics(option.font)
        f2 = QFont(option.font)
        f2.setPointSizeF(option.font.pointSizeF() * 0.8)
        fm2 = QFontMetrics(f2)
        text = index.data(ROLE_SUB) or ""
        br = fm.boundingRect(QRect(0, 0, self._maxw(), 100000), Qt.TextWordWrap, text) if text else QRect()
        pm, isz = None, QSize(0, 0)
        att = index.data(ROLE_KEY)
        if isinstance(att, dict):
            pm = thumb_pixmap(att)
            if pm:
                isz = pm.size().scaled(min(self.IMG_W, self._maxw()), self.IMG_H, Qt.KeepAspectRatio)
        gap = 6 if (pm and text) else 0
        return fm, f2, fm2, br, text, pm, isz, gap

    def sizeHint(self, option, index):
        w = self.view.viewport().width()
        if index.data(ROLE_FLAG) == "day":
            return QSize(w, 34)
        fm, f2, fm2, br, _, pm, isz, gap = self._metrics(option, index)
        return QSize(w, isz.height() + gap + br.height() + fm2.height() + 2 * self.PAD + 10)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = option.rect
        flag = index.data(ROLE_FLAG) or ""
        if flag == "day":
            f = QFont(option.font)
            f.setPointSizeF(option.font.pointSizeF() * 0.85)
            p.setFont(f)
            p.setPen(QColor(C["muted"]))
            p.drawText(r, Qt.AlignCenter, index.data(ROLE_SUB) or "")
            p.restore()
            return
        fm, f2, fm2, br, text, pm, isz, gap = self._metrics(option, index)
        when = index.data(ROLE_NAME) or ""
        out = flag in ("out", "pending")
        bw = max(br.width(), isz.width(), fm2.horizontalAdvance(when)) + 2 * self.PAD
        bh = isz.height() + gap + br.height() + fm2.height() + 2 * self.PAD
        x = r.right() - bw - 10 if out else r.left() + 10
        bubble = QRect(x, r.top() + 5, bw, bh)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(C["accent"] if out else C["surface2"]))
        if flag == "pending":
            p.setOpacity(0.6)
        p.drawRoundedRect(bubble, 14, 14)
        y = bubble.top() + self.PAD
        if pm:
            ir = QRect(x + self.PAD, y, isz.width(), isz.height())
            path = QPainterPath()
            path.addRoundedRect(QRectF(ir), 10, 10)
            p.save()
            p.setClipPath(path)
            p.drawPixmap(ir, pm)
            p.restore()
            y += isz.height() + gap
        if text:
            p.setPen(QColor("white" if out else C["text"]))
            p.setFont(option.font)
            p.drawText(QRect(x + self.PAD, y, br.width() + 1, br.height()), Qt.TextWordWrap, text)
        p.setFont(f2)
        p.setPen(QColor("#dbeefa" if out else C["muted"]))
        p.drawText(QRect(x + self.PAD, bubble.bottom() - self.PAD - fm2.height() + 2, bw - 2 * self.PAD, fm2.height()),
                   Qt.AlignRight | Qt.AlignVCenter, when)
        p.restore()


class MessagesPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.thread = None
        self.pending = {}  # thread -> [(tekst, ms)]
        self.stack = QStackedWidget()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)

        # lista wątków
        lp = QWidget()
        ll = QVBoxLayout(lp)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Szukaj w wiadomościach…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(svg_icon("search", C["muted"]), QLineEdit.LeadingPosition)
        self.list = make_list()
        self.list.setUniformItemSizes(True)
        self.delegate = RowDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.empty = QLabel("Ładowanie wiadomości z telefonu…")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)
        ll.addWidget(self.search)
        ll.addWidget(self.list, 1)
        ll.addWidget(self.empty)
        self.stack.addWidget(lp)

        # rozmowa
        cp = QWidget()
        cl = QVBoxLayout(cp)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(8)
        head = QHBoxLayout()
        back = QPushButton("←")
        back.setObjectName("ghost")
        back.setStyleSheet("font-size: 16pt; padding: 2px 10px;")
        back.clicked.connect(self.back)
        self.c_avatar = QLabel()
        self.c_name = QLabel()
        self.c_name.setStyleSheet("font-weight: 600; font-size: 12pt;")
        self.c_num = QLabel()
        self.c_num.setObjectName("muted")
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(self.c_name)
        names.addWidget(self.c_num)
        self.c_call = QPushButton()
        self.c_call.setObjectName("green")
        self.c_call.setStyleSheet("border-radius: 18px; min-width: 36px; min-height: 36px; max-width: 36px; max-height: 36px; padding: 0;")
        self.c_call.setIcon(svg_icon("call"))
        self.c_call.setIconSize(QSize(18, 18))
        self.c_call.setToolTip("Zadzwoń")
        head.addWidget(back)
        head.addWidget(self.c_avatar)
        head.addSpacing(6)
        head.addLayout(names, 1)
        head.addWidget(self.c_call)
        cl.addLayout(head)
        cl.addWidget(sep())
        self.bubbles = QListWidget()
        self.bubbles.setObjectName("bubbles")
        self.bubbles.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.bubbles.setResizeMode(QListWidget.Adjust)
        self.bubbles.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.bubbles.setSelectionMode(QListWidget.NoSelection)
        self.bubbles.setFocusPolicy(Qt.NoFocus)
        self.bubbles.setItemDelegate(BubbleDelegate(self.bubbles))
        self.bubbles.itemClicked.connect(self._bubble_clicked)
        self._want = None
        app.sms.attachment.connect(self._on_attachment)
        cl.addWidget(self.bubbles, 1)
        inp = QHBoxLayout()
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Napisz SMS…  (Enter wysyła, Shift+Enter nowa linia)")
        self.input.setFixedHeight(64)
        self.input.installEventFilter(self)
        self.send = QPushButton()
        self.send.setObjectName("accent")
        self.send.setStyleSheet("border-radius: 22px; min-width: 44px; min-height: 44px; max-width: 44px; max-height: 44px; padding: 0;")
        self.send.setIcon(svg_icon("send"))
        self.send.setIconSize(QSize(20, 20))
        self.send.setToolTip("Wyślij")
        inp.addWidget(self.input, 1)
        inp.addWidget(self.send, 0, Qt.AlignBottom)
        cl.addLayout(inp)
        self.stack.addWidget(cp)

        self.search.textChanged.connect(self.fill)
        self.list.itemActivated.connect(self._clicked)
        self.list.itemClicked.connect(self._clicked)
        self.delegate.callClicked.connect(lambda n, _: app.dial(n))
        self.delegate.smsClicked.connect(lambda n, name: app.open_sms(n, name))
        self.send.clicked.connect(self.do_send)
        self.c_call.clicked.connect(lambda: self.thread is not None and self._number() and app.dial(self._number()))
        app.sms.changed.connect(self.on_changed)
        self._rt = QTimer(self)
        self._rt.setSingleShot(True)
        self._rt.setInterval(120)
        self._rt.timeout.connect(self.render_thread)
        app.sms.thread_changed.connect(lambda t: t == self.thread and self._rt.start())

    # --- lista
    def _clicked(self, it):
        if getattr(self.delegate, "_ate", False):
            self.delegate._ate = False
            return
        self.open_thread(it.data(ROLE_FLAG + 1))

    def activate(self):
        if not self.app.sms.threads:
            asyncio.ensure_future(self.app.sms.load())
        self.fill()
        if self.stack.currentIndex() == 0:
            self.search.setFocus()

    def on_changed(self):
        if self.isVisible() and self.stack.currentIndex() == 0:
            self.fill()

    def fill(self, *_):
        q = fold(self.search.text().strip())
        self.list.clear()
        n = 0
        for m in self.app.sms.sorted_threads():
            title = self.app.sms.title(m["thread"])
            text = msg_text(m).replace("\n", " ")
            if q and q not in fold(title) and q not in fold(text):
                continue
            prefix = "Ty: " if m["type"] == 2 else ""
            it = QListWidgetItem()
            it.setData(ROLE_NAME, title)
            it.setData(ROLE_NUM, m["addresses"][0] if m["addresses"] else "")
            it.setData(ROLE_KEY, num_key(m["addresses"][0]) if m["addresses"] else title)
            it.setData(ROLE_SUB, f"{fmt_when(m['date'])} · {prefix}{text}")
            it.setData(ROLE_FLAG, "unread" if (m["type"] == 1 and not m["read"]) else "")
            it.setData(ROLE_FLAG + 1, m["thread"])
            self.list.addItem(it)
            n += 1
            if n >= 400:
                break
        self.empty.setVisible(n == 0)
        if n == 0:
            self.empty.setText("Ładowanie wiadomości z telefonu…" if not self.app.sms.threads and not q
                               else "Nic nie znaleziono.")

    # --- rozmowa
    def _number(self):
        m = self.app.sms.threads.get(self.thread)
        return m["addresses"][0] if m and m["addresses"] else ""

    def in_chat(self):
        return self.stack.currentIndex() == 1

    def _bubble_clicked(self, it):
        att = it.data(ROLE_KEY)
        if not isinstance(att, dict):
            return
        self._want = att.get("uid") or True
        want = self._want

        async def go():
            try:
                await self.app.sms.request_attachment(att)
            except Exception as e:  # noqa: BLE001
                self.app.notify("PhoneLink – zdjęcie", str(e), error=True)
                return
            await asyncio.sleep(25)
            if self._want == want:
                self._want = None
                self.app.notify("PhoneLink – zdjęcie", "Telefon nie przesłał pliku. Spróbuj jeszcze raz.", error=True)
        asyncio.ensure_future(go())

    def _on_attachment(self, path, name):
        if self._want and path:
            self._want = None
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def back(self):
        self.thread = None
        self.stack.setCurrentIndex(0)
        self.fill()
        self.search.setFocus()

    def open_thread(self, t):
        if t is None or (t == self.thread and self.in_chat()):
            return
        self.thread = t
        title = self.app.sms.title(t)
        num = self._number()
        self.c_name.setText(title)
        self.c_num.setText(num if title != num else "")
        self.c_num.setVisible(title != num)
        self.c_avatar.setPixmap(avatar_pixmap(title, num_key(num) or title, 36))
        self.stack.setCurrentIndex(1)
        self.render_thread()
        self.input.setFocus()

        async def go():
            try:
                await self.app.sms.open_thread(t)
            except Exception as e:  # noqa: BLE001
                self.app.notify("PhoneLink – SMS", str(e), error=True)
        asyncio.ensure_future(go())

    def render_thread(self):
        if self.thread is None:
            return
        msgs = sorted(self.app.sms.msgs.get(self.thread, {}).values(), key=lambda m: m["date"])
        pend = self.pending.get(self.thread, [])
        pend[:] = [(txt, ts) for txt, ts in pend
                   if not any(m["type"] == 2 and m["body"].strip() == txt and m["date"] >= ts - 60000 for m in msgs)]
        sb = self.bubbles.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 30
        self.bubbles.clear()
        last_day = None
        for m in msgs:
            day = time.strftime("%Y%m%d", time.localtime(m["date"] / 1000))
            if day != last_day:
                last_day = day
                t = time.localtime(m["date"] / 1000)
                now = time.localtime()
                if t[:3] == now[:3]:
                    label = "Dzisiaj"
                elif time.strftime("%Y%m%d", time.localtime(time.time() - 86400)) == day:
                    label = "Wczoraj"
                else:
                    label = time.strftime("%d.%m.%Y", t)
                it = QListWidgetItem()
                it.setData(ROLE_FLAG, "day")
                it.setData(ROLE_SUB, label)
                self.bubbles.addItem(it)
            it = QListWidgetItem()
            it.setData(ROLE_FLAG, "out" if m["type"] == 2 else "in")
            att = media_attachment(m)
            if att and thumb_pixmap(att):
                it.setData(ROLE_KEY, att)
                it.setData(ROLE_SUB, m["body"].strip())
                it.setToolTip("Kliknij, aby otworzyć w pełnym rozmiarze")
            else:
                it.setData(ROLE_SUB, msg_text(m))
            it.setData(ROLE_NAME, time.strftime("%H:%M", time.localtime(m["date"] / 1000)))
            self.bubbles.addItem(it)
        for txt, ts in pend:
            it = QListWidgetItem()
            it.setData(ROLE_FLAG, "pending")
            it.setData(ROLE_SUB, txt)
            it.setData(ROLE_NAME, "Wysyłanie…")
            self.bubbles.addItem(it)
        if at_bottom or not msgs:
            QTimer.singleShot(0, self.bubbles.scrollToBottom)

    def eventFilter(self, obj, e):
        if obj is self.input and e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Return, Qt.Key_Enter) \
                and not e.modifiers() & Qt.ShiftModifier:
            self.do_send()
            return True
        return super().eventFilter(obj, e)

    def do_send(self):
        txt = self.input.toPlainText().strip()
        t = self.thread
        if not txt or t is None:
            return
        self.input.clear()
        self.pending.setdefault(t, []).append((txt, int(time.time() * 1000)))
        self.render_thread()
        self.bubbles.scrollToBottom()

        async def go():
            try:
                await self.app.sms.reply(t, txt)
            except Exception as e:  # noqa: BLE001
                self.pending[t] = [x for x in self.pending.get(t, []) if x[0] != txt]
                self.render_thread()
                self.app.notify("Nie udało się wysłać SMS", str(e), error=True)
        asyncio.ensure_future(go())


# ---------------------------------------------------------------- okno rozmowy
class CallWindow(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.Window | Qt.WindowStaysOnTopHint)
        self.app = app
        self.tel = app.tel
        self.path = None
        self.setObjectName("root")
        self.setWindowTitle("PhoneLink – rozmowa")
        self.setWindowIcon(icon("call-start") if not icon("call-start").isNull() else svg_icon("call", C["green"]))
        self.setFixedWidth(400)
        self.out_name = ""
        self._out_pending = False
        self._audio_menu = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 28, 24, 24)
        lay.setSpacing(6)
        self.avatar = QLabel()
        self.avatar.setAlignment(Qt.AlignCenter)
        self.name = QLabel()
        self.name.setObjectName("bigname")
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setWordWrap(True)
        self.number = QLabel()
        self.number.setObjectName("muted")
        self.number.setAlignment(Qt.AlignCenter)
        self.state = QLabel()
        self.state.setObjectName("state")
        self.state.setAlignment(Qt.AlignCenter)
        self.others = QLabel()
        self.others.setObjectName("muted")
        self.others.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.avatar)
        lay.addSpacing(8)
        lay.addWidget(self.name)
        lay.addWidget(self.number)
        lay.addSpacing(4)
        lay.addWidget(self.state)
        lay.addWidget(self.others)
        self.route = QLabel()
        self.route.setObjectName("muted")
        self.route.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.route)
        lay.addSpacing(16)

        self.keypad = QWidget()
        g = QGridLayout(self.keypad)
        g.setSpacing(10)
        for i, k in enumerate("123456789*0#"):
            b = QPushButton(k)
            b.setObjectName("key")
            b.clicked.connect(lambda _=False, k=k: self.tel.run(self.tel.tones(k)))
            g.addWidget(b, i // 3, i % 3, Qt.AlignCenter)
        self.keypad.hide()
        lay.addWidget(self.keypad)

        row = QHBoxLayout()
        row.setSpacing(18)
        self.b_mute = self._round(svg_icon("mic", C["text"]), "Wycisz mikrofon", checkable=True)
        self.b_keys = self._round(svg_icon("dialpad", C["text"]), "Klawiatura", checkable=True)
        self.b_audio = self._round(svg_icon("speaker", C["text"]), "Wybierz słuchawki / głośnik / mikrofon")
        self.b_route = self._round(svg_icon("phone_dev", C["text"]), "Przenieś rozmowę na telefon")
        self.b_answer = self._round(svg_icon("call"), "Odbierz", obj="green")
        self.b_hang = self._round(svg_icon("call", rotate=135), "Rozłącz", obj="red")
        row.setSpacing(12)
        row.addStretch(1)
        for b in (self.b_mute, self.b_keys, self.b_audio, self.b_route, self.b_answer, self.b_hang):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        self.b_mute.toggled.connect(lambda on: app.set_mute(on))
        self.b_keys.toggled.connect(lambda on: (self.keypad.setVisible(on), self.adjustSize()))
        self.b_answer.clicked.connect(lambda: self.path and self.tel.run(self.tel.answer(self.path)))
        self.b_audio.clicked.connect(lambda: asyncio.ensure_future(self.show_audio_menu()))
        self.b_route.clicked.connect(lambda: app.toggle_route())
        self.b_hang.clicked.connect(lambda: self.path and self.tel.run(self.tel.hangup(self.path)))

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tel.changed.connect(self.refresh)

    def _round(self, ic, tip, checkable=False, obj=""):
        b = QPushButton()
        b.setObjectName(obj or "round")
        if obj:
            b.setStyleSheet("border-radius: 28px; min-width: 56px; min-height: 56px; max-width: 56px; max-height: 56px; padding: 0;")
        b.setIcon(ic)
        b.setIconSize(QSize(24, 24))
        b.setToolTip(tip)
        b.setCheckable(checkable)
        b.setCursor(Qt.PointingHandCursor)
        return b

    def refresh(self):
        self.path = self.tel.primary_call()
        if not self.path:
            if self.isVisible():
                self.hide()
            self.b_mute.setChecked(False)
            self.b_keys.setChecked(False)
            self.out_name = ""
            return
        props = self.tel.calls[self.path]
        st = props.get("State", "")
        num = props.get("LineIdentification", "") or ""
        name = props.get("Name") or self.app.name_for(num)
        self.name.setText(name or num or "Nieznany numer")
        self.number.setText(num if name else "")
        self.number.setVisible(bool(name))
        self.avatar.setPixmap(avatar_pixmap(name or num or "?", num_key(num) or name or "?", 96))
        ringing = st in ("incoming", "waiting")
        self.b_answer.setVisible(ringing)
        self.b_mute.setVisible(not ringing)
        self.b_keys.setVisible(st == "active")
        active = st == "active"
        on_pc = self.tel.transport.get("State") == "active"
        self.b_audio.setVisible(not ringing)
        self.b_route.setVisible(active)
        self.b_route.setIcon(svg_icon("phone_dev" if on_pc else "laptop", C["text"]))
        self.b_route.setToolTip("Przenieś rozmowę na telefon" if on_pc else "Przenieś rozmowę na komputer")
        if active and on_pc:
            self.route.setText("🔊 Dźwięk na komputerze" + (f" · {self.out_name}" if self.out_name else ""))
            if not self.out_name and not self._out_pending:
                asyncio.ensure_future(self.update_out_name())
        elif active:
            self.route.setText("📱 Dźwięk na telefonie")
        else:
            self.route.setText("")
        self.route.setVisible(bool(self.route.text()))
        self.b_hang.setToolTip("Odrzuć" if ringing else "Rozłącz")
        extra = len(self.tel.calls) - 1
        self.others.setText(f"+ {extra} inne połączenie" if extra == 1 else (f"+ {extra} inne połączenia" if extra > 1 else ""))
        self.others.setVisible(extra > 0)
        self.tick()
        self.adjustSize()
        if not self.isVisible():
            self.show()

    async def update_out_name(self):
        self._out_pending = True
        try:
            sinks, _, call_in, _, (dsink, _) = await audio_state(self.tel.address)
            dev = current_device(sinks, call_in, "sink", dsink)
            self.out_name = dev.get("description", "") if dev else ""
        except Exception:
            self.out_name = ""
        self._out_pending = False
        if self.out_name:
            self.refresh()

    async def show_audio_menu(self):
        try:
            sinks, sources, call_in, call_out, (dsink, dsrc) = await audio_state(self.tel.address)
        except Exception as e:  # noqa: BLE001
            self.app.notify("PhoneLink – audio", str(e), error=True)
            return
        cur_out = current_device(sinks, call_in, "sink", dsink)
        cur_in = current_device(sources, call_out, "source", dsrc)
        m = QMenu(self)
        h = m.addAction("Słuchaj przez")
        h.setEnabled(False)
        for x in sinks:
            a = m.addAction(x.get("description") or x.get("name"))
            a.setCheckable(True)
            a.setChecked(cur_out is not None and x.get("index") == cur_out.get("index"))
            a.triggered.connect(lambda _=False, n=x.get("name"), d=x.get("description"): self._move("sink", n, d))
        m.addSeparator()
        h = m.addAction("Mów przez")
        h.setEnabled(False)
        for x in sources:
            a = m.addAction(x.get("description") or x.get("name"))
            a.setCheckable(True)
            a.setChecked(cur_in is not None and x.get("index") == cur_in.get("index"))
            a.triggered.connect(lambda _=False, n=x.get("name"): self._move("source", n, None))
        self._audio_menu = m
        m.popup(self.b_audio.mapToGlobal(self.b_audio.rect().bottomLeft()))

    def _move(self, kind, name, desc):
        async def go():
            try:
                await move_call_audio(kind, name, self.tel.address)
                if kind == "sink" and desc:
                    self.out_name = desc
                    self.refresh()
            except Exception as e:  # noqa: BLE001
                self.app.notify("PhoneLink – audio", str(e), error=True)
        asyncio.ensure_future(go())

    def tick(self):
        if not self.path or self.path not in self.tel.calls:
            return
        st = self.tel.calls[self.path].get("State", "")
        txt = STATE_PL.get(st, st)
        since = self.tel.active_since.get(self.path)
        if st == "active" and since:
            s = int(time.time() - since)
            txt = f"{s // 60:02d}:{s % 60:02d}"
        self.state.setText(txt)


# ---------------------------------------------------------------- SMS
class SmsDialog(QDialog):
    def __init__(self, app, number, name):
        super().__init__(None)
        self.app = app
        self.number = number
        self.setObjectName("root")
        self.setWindowTitle(f"SMS – {name or number}")
        self.setWindowIcon(icon("mail-message-new") if not icon("mail-message-new").isNull() else svg_icon("sms", C["accent"]))
        self.resize(420, 320)
        self.setAttribute(Qt.WA_DeleteOnClose)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(12)
        head = QHBoxLayout()
        av = QLabel()
        av.setPixmap(avatar_pixmap(name or number, num_key(number) or name, 44))
        info = QVBoxLayout()
        info.setSpacing(0)
        n = QLabel(name or number)
        n.setStyleSheet("font-weight: 600; font-size: 12pt;")
        info.addWidget(n)
        if name:
            m = QLabel(number)
            m.setObjectName("muted")
            info.addWidget(m)
        head.addWidget(av)
        head.addSpacing(8)
        head.addLayout(info, 1)
        lay.addLayout(head)
        lay.addWidget(sep())

        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Treść wiadomości…")
        lay.addWidget(self.text, 1)

        bot = QHBoxLayout()
        self.counter = QLabel("0")
        self.counter.setObjectName("muted")
        kde = QPushButton("Otwórz rozmowy w KDE Connect")
        kde.setObjectName("ghost")
        kde.setIcon(icon("kdeconnect", "smartphone"))
        kde.clicked.connect(lambda: (QProcess.startDetached("kdeconnect-sms", []), self.close()))
        self.send = QPushButton("Wyślij")
        self.send.setObjectName("accent")
        self.send.setIcon(svg_icon("send"))
        self.send.setEnabled(False)
        bot.addWidget(kde)
        bot.addStretch(1)
        bot.addWidget(self.counter)
        bot.addSpacing(8)
        bot.addWidget(self.send)
        lay.addLayout(bot)

        self.text.textChanged.connect(self.update_counter)
        self.send.clicked.connect(self.do_send)
        self.text.installEventFilter(self)

    def eventFilter(self, obj, e):
        if obj is self.text and e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Return, Qt.Key_Enter) \
                and e.modifiers() & Qt.ControlModifier:
            self.do_send()
            return True
        return super().eventFilter(obj, e)

    def update_counter(self):
        t = self.text.toPlainText()
        gsm = all(ord(c) < 128 for c in t)
        per = 160 if gsm else 70
        parts = max(1, -(-len(t) // per)) if t else 0
        self.counter.setText(f"{len(t)} zn. · {parts} SMS" if t else "0")
        self.send.setEnabled(bool(t.strip()))

    def do_send(self):
        t = self.text.toPlainText().strip()
        if not t:
            return
        self.send.setEnabled(False)
        self.send.setText("Wysyłanie…")

        async def go():
            try:
                await send_sms(self.number, t)
                self.app.notify("SMS wysłany", f"Do: {self.windowTitle()[6:]}")
                self.close()
            except Exception as e:  # noqa: BLE001
                self.app.notify("Nie udało się wysłać SMS", str(e), error=True)
                self.send.setText("Wyślij")
                self.send.setEnabled(True)
        asyncio.ensure_future(go())


# ---------------------------------------------------------------- ekran telefonu: parowanie adb
class PairDialog(QDialog):
    def __init__(self, app, ip):
        super().__init__(None)
        self.app = app
        self.setObjectName("root")
        self.setWindowTitle("Ekran telefonu – pierwsze połączenie")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(10)
        info = QLabel(
            "<b>Jednorazowo na telefonie:</b><br>"
            "1. Ustawienia → Informacje o telefonie (u części producentów dalej: Wersja albo "
            "Informacje o oprogramowaniu) → stuknij 7× „Numer wersji” lub „Numer kompilacji” "
            "(włączy się Opcje programisty).<br>"
            "2. Opcje programisty → <b>Debugowanie bezprzewodowe</b> → włącz.<br>"
            "3. Stuknij „Paruj urządzenie za pomocą kodu parowania” i przepisz poniżej "
            "adres IP:port oraz kod.<br>"
            "Telefon i komputer muszą być w tej samej sieci Wi-Fi.")
        info.setWordWrap(True)
        info.setTextFormat(Qt.RichText)
        lay.addWidget(info)
        self.addr = QLineEdit(f"{ip}:" if ip else "")
        self.addr.setPlaceholderText("Adres do parowania, np. 192.168.1.20:37099")
        self.code = QLineEdit()
        self.code.setPlaceholderText("Kod parowania (6 cyfr)")
        self.conn = QLineEdit()
        self.conn.setPlaceholderText("Adres IP i port z ekranu „Debugowanie bezprzewodowe” (opcjonalnie)")
        for w in (self.addr, self.code, self.conn):
            lay.addWidget(w)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        cancel = QPushButton("Anuluj")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.close)
        self.ok = QPushButton("Sparuj i pokaż ekran")
        self.ok.setObjectName("accent")
        self.ok.clicked.connect(self.go)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay.addLayout(row)
        QTimer.singleShot(0, lambda: (self.addr.setFocus(), self.addr.deselect(), self.addr.end(False)))

    def go(self):
        addr, code, conn = self.addr.text().strip(), self.code.text().strip(), self.conn.text().strip()
        if not re.fullmatch(r"[\w.\-]+:\d+", addr) or not code:
            self.status.setText("Podaj adres w formacie IP:port i kod z telefonu.")
            return
        self.ok.setEnabled(False)
        self.status.setText("Parowanie…")

        async def run():
            rc, out, err = await run_cmd("adb", "pair", addr, code)
            if "Successfully paired" not in out + err:
                self.status.setText("Nie udało się sparować: " + ((err or out).strip()[-200:] or f"kod {rc}"))
                self.ok.setEnabled(True)
                return
            if conn:
                await run_cmd("adb", "connect", conn)
            self.status.setText("Sparowano. Łączenie…")
            await asyncio.sleep(2)
            self.close()
            self.app.mirror_screen()
        asyncio.ensure_future(run())


# ---------------------------------------------------------------- aplikacja
class App:
    def __init__(self, qapp):
        self.qapp = qapp
        self.tel = DemoTelephony() if DEMO else Telephony()
        self.history = History()
        self.contacts = []
        self.by_key = {}
        self.muted = False
        self.call_notifs = {}  # id powiadomienia -> ścieżka połączenia
        self.phone_status = {}
        self.missed = 0
        self.sms_notifs = {}  # id powiadomienia -> wątek
        try:
            self.state = json.loads(STATE_FILE.read_text())
        except Exception:
            self.state = {}
        self._pair = None
        self.connecting = False
        self.connect_step = ""
        self._spin_angle = 0
        self._spin = QTimer()
        self._spin.setInterval(80)
        self._spin.timeout.connect(self._spin_tick)
        self.sms = DemoSmsStore(self) if DEMO else SmsStore(self)
        self.reload_contacts()

        self.main = MainWindow(self)
        self.callwin = CallWindow(self)

        self.tray = QSystemTrayIcon(self.tray_icon())
        self.tray.setToolTip("PhoneLink")
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self.build_menu)
        self.build_menu()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray)
        self.tray.show()

        self.tel.changed.connect(self.on_changed)
        self.tel.incoming.connect(self.on_incoming)
        self.tel.ended.connect(self.on_ended)
        self.tel.error.connect(lambda e: self.notify("PhoneLink – błąd", e, error=True))
        self.tel.notif.connect(self.on_notif)
        self.tel.sms.connect(self.sms.on_signal)
        self.sms.incoming.connect(self.on_sms)

        self.server = QLocalServer()
        QLocalServer.removeServer(SOCKET_NAME)
        self.server.listen(SOCKET_NAME)
        self.server.newConnection.connect(self.on_ipc)

        self.contacts_timer = QTimer()
        self.contacts_timer.timeout.connect(self.reload_contacts)
        self.contacts_timer.start(120_000)
        self.status_timer = QTimer()
        self.status_timer.timeout.connect(lambda: self.tel.bus and asyncio.ensure_future(self.poll_phone_status()))
        self.status_timer.start(30_000)

    # --- status telefonu (KDE Connect: bateria, zasięg)
    async def poll_phone_status(self):
        base = "/modules/kdeconnect/devices"
        st = {}
        try:
            xml = (await self.tel.call(KDC, base, "org.freedesktop.DBus.Introspectable", "Introspect"))[0]
            for dev in re.findall(r"<node name=[\x22]([^\x22]+)", xml):
                try:
                    d = (await self.tel.call(KDC, f"{base}/{dev}", "org.freedesktop.DBus.Properties",
                                             "GetAll", "s", ["org.kde.kdeconnect.device"]))[0]
                except Exception:
                    continue
                if not (d.get("isReachable") and d["isReachable"].value):
                    continue
                st["name"] = d["name"].value if "name" in d else ""
                st["ips"] = list(d["reachableAddresses"].value) if "reachableAddresses" in d else []
                self.sms.set_device(f"{base}/{dev}")
                for sub in ("battery", "connectivity_report"):
                    path = f"{base}/{dev}/{sub}"
                    try:
                        x = (await self.tel.call(KDC, path, "org.freedesktop.DBus.Introspectable", "Introspect"))[0]
                        for ifc in re.findall(r"<interface name=[\x22](org\.kde\.kdeconnect\.device\.[^\x22]+)", x):
                            props = (await self.tel.call(KDC, path, "org.freedesktop.DBus.Properties",
                                                         "GetAll", "s", [ifc]))[0]
                            for k, v in props.items():
                                st[k.lower()] = v.value
                    except Exception:
                        pass
                break
        except Exception:
            pass
        self.phone_status = st
        self.on_changed()

    def status_text(self, long=False):
        if not self.tel.ags:
            return "Telefon niepołączony (Bluetooth)"
        st = self.phone_status
        parts = [self.tel.phone_name or st.get("name") or "Telefon"]
        ch = st.get("charge")
        if isinstance(ch, int) and ch >= 0:
            parts.append(f"🔋 {ch}%" + (" ⚡" if st.get("ischarging") else ""))
        strength = st.get("cellularnetworkstrength")
        ntype = st.get("cellularnetworktype") or ""
        if isinstance(strength, int) and strength >= 0:
            bars = "▂▄▆█"[:min(4, strength)] + "·" * (4 - min(4, strength))
            parts.append(f"📶 {ntype} {bars}".replace("  ", " "))
        elif ntype:
            parts.append(f"📶 {ntype}")
        if long and not st:
            parts.append("brak danych z KDE Connect")
        return " · ".join(parts)

    def save_state(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            STATE_FILE.write_text(json.dumps(self.state, indent=1))
        except OSError:
            pass

    def spin_icon(self, color="#ffffff"):
        pm = QPixmap(32, 32)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor(color), 4)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(QRect(4, 4, 24, 24), int(-self._spin_angle * 16), 270 * 16)
        p.end()
        return QIcon(pm)

    def _spin_tick(self):
        self._spin_angle = (self._spin_angle + 30) % 360
        self.main.btn_connect.setIcon(self.spin_icon())

    def set_connecting(self, on, step=""):
        self.connecting = on
        self.connect_step = step
        if on:
            if not self._spin.isActive():
                self._spin.start()
            self.main.btn_connect.setText("")
        else:
            self._spin.stop()
            self.main.btn_connect.setIcon(QIcon())
            self.main.btn_connect.setText("Połącz")
        self.on_changed()

    def connect_phone(self):
        if self.connecting:
            return

        async def go():
            self.set_connecting(True, "Łączenie z telefonem…")
            try:
                try:
                    self.set_connecting(True, "Sprawdzam Bluetooth…")
                    if await self.phone_bt_on():
                        self.set_connecting(True, "Włączam Bluetooth…")
                        await asyncio.sleep(3)
                except Exception:
                    pass
                name, err = None, None
                for i in range(3):
                    self.set_connecting(True, "Łączenie…" + (f" (próba {i + 1})" if i else ""))
                    try:
                        name = await self.tel.connect_phone(self.state.get("last_address", ""))
                        break
                    except Exception as e:  # noqa: BLE001
                        err = e
                        await asyncio.sleep(3)
                if name is None:
                    self.notify("Nie udało się połączyć", str(err), error=True)
                    return
                self.set_connecting(True, f"Łączenie z {name[:10]}…")
                for _ in range(12):
                    await asyncio.sleep(1)
                    await self.tel.refresh()
                    if self.tel.ags:
                        return
                self.notify("Telefon nie odpowiada",
                            "Sprawdź, czy Bluetooth w telefonie jest włączony i czy laptop ma zgodę na połączenia telefoniczne.",
                            error=True)
            finally:
                self.set_connecting(False)
        asyncio.ensure_future(go())

    def phone_ip(self):
        for ip in self.phone_status.get("ips") or []:
            if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip):
                return ip
        return ""

    async def adb_serial(self):
        ip = self.phone_ip()
        _, out, _ = await run_cmd("adb", "devices")
        devs = [l.split()[0] for l in out.splitlines()[1:] if l.strip().endswith("device")]
        for d in devs:
            if ip and d.startswith(ip + ":"):
                return d
        _, out, _ = await run_cmd("adb", "mdns", "services")
        for line in out.splitlines():
            if "_adb-tls-connect" in line and line.split():
                target = line.split()[-1]
                if not ip or target.startswith(ip + ":"):
                    _, o2, e2 = await run_cmd("adb", "connect", target)
                    if "connected to" in o2 and "failed" not in o2 and "cannot" not in o2:
                        return target
        if ip:
            _, o2, _ = await run_cmd("adb", "connect", f"{ip}:5555")
            if "connected to" in o2 and "failed" not in o2 and "cannot" not in o2:
                return f"{ip}:5555"
        if devs:
            return next((d for d in devs if re.fullmatch(r"\d+\.\d+\.\d+\.\d+:\d+", d)), devs[0])
        return None

    async def phone_bt_on(self):
        """Włącza Bluetooth w telefonie przez adb. Zwraca True, jeśli trzeba było go włączyć."""
        if not shutil.which("adb"):
            return False
        serial = await self.adb_serial()
        if not serial:
            return False
        _, out, _ = await run_cmd("adb", "-s", serial, "shell", "settings", "get", "global", "bluetooth_on")
        if out.strip() == "1":
            return False
        _, out, err = await run_cmd("adb", "-s", serial, "shell", "cmd", "bluetooth_manager", "enable")
        return "Success" in out + err

    def mirror_screen(self):
        async def go():
            if DEMO:
                self.notify("Tryb demo", "Ekran telefonu działa tylko z prawdziwym telefonem.")
                return
            if not shutil.which("scrcpy") or not shutil.which("adb"):
                self.notify("Brakuje scrcpy",
                            "Zainstaluj w terminalu: sudo pacman -S scrcpy android-tools", error=True)
                return
            serial = await self.adb_serial()
            if not serial:
                self._pair = PairDialog(self, self.phone_ip())
                self._pair.show()
                self._pair.raise_()
                self._pair.activateWindow()
                return
            name = self.tel.phone_name or self.phone_status.get("name") or "Telefon"
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with open(SCRCPY_LOG, "w") as log:
                proc = await asyncio.create_subprocess_exec(
                    "scrcpy", "-s", serial, "--window-title", name, "--no-audio", "--stay-awake",
                    stdout=log, stderr=log, start_new_session=True)
            try:
                await asyncio.wait_for(proc.wait(), 4)
                tail = SCRCPY_LOG.read_text(errors="replace").strip().splitlines()[-3:]
                self.notify("Ekran telefonu się nie uruchomił", "\n".join(tail) or f"kod {proc.returncode}", error=True)
            except asyncio.TimeoutError:
                pass
        asyncio.ensure_future(go())

    def clear_missed(self):
        if self.missed:
            self.missed = 0
            self.on_changed()

    # --- tray
    def tray_icon(self):
        pm = QPixmap(64, 64)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        if self.tel.calls:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["green"]))
            p.drawEllipse(2, 2, 60, 60)
            svg_icon("call").paint(p, QRect(14, 14, 36, 36))
        else:
            col = QApplication.palette().windowText().color().name() if self.tel.ags else "#7f8794"
            svg_icon("call", col).paint(p, QRect(4, 4, 56, 56))
            if not self.tel.ags:
                p.setPen(QPen(QColor(C["red"]), 6))
                p.drawLine(10, 54, 54, 10)
        if self.missed:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(C["red"]))
            p.drawEllipse(32, 0, 32, 32)
            f = QFont()
            f.setBold(True)
            f.setPixelSize(22)
            p.setFont(f)
            p.setPen(QColor("white"))
            p.drawText(QRect(32, 0, 32, 32), Qt.AlignCenter, str(min(self.missed, 9)))
        p.end()
        return QIcon(pm)

    def build_menu(self):
        m = self.menu
        m.clear()
        head = m.addAction(svg_icon("phone_dev", C["muted"]), self.status_text(long=True))
        head.setEnabled(False)
        if not self.tel.ags and self.connecting:
            m.addAction(self.spin_icon(C["accent"]), self.connect_step or "Łączenie…").setEnabled(False)
        elif not self.tel.ags:
            m.addAction(svg_icon("call", C["accent"]), "Połącz z telefonem", self.connect_phone)
        m.addSeparator()
        if self.tel.calls:
            def show_call():
                self.callwin.refresh()
                self.callwin.raise_()
                self.callwin.activateWindow()
            m.addAction(svg_icon("call", C["green"]), "Pokaż rozmowę", show_call)
            m.addAction(svg_icon("call", C["red"], 135), "Rozłącz wszystko",
                        lambda: self.tel.run(self.tel.hangup_all()))
            m.addSeparator()
        title = "Ostatnie połączenia" + (f"  ({self.missed} nieodebr.)" if self.missed else "")
        recent = m.addMenu(svg_icon("call", C["muted"]), title)
        for e in self.history.items[:8]:
            name = self.name_for(e["number"]) or e["number"] or "Nieznany numer"
            arrow = "↙" if e["dir"] == "in" else "↗"
            t = time.strftime("%H:%M", time.localtime(e["ts"]))
            label = f"{arrow} {name}  ·  {t}" + ("  · nieodebrane" if e.get("missed") else "")
            recent.addAction(label, lambda n=e["number"]: self.dial(n))
        if not self.history.items:
            recent.addAction("Brak połączeń").setEnabled(False)
        m.addSeparator()
        m.addAction(svg_icon("search", C["muted"]), "Kontakty", lambda: self.open_main(0))
        m.addAction(svg_icon("sms", C["muted"]), "Wiadomości", lambda: self.open_main(3))
        m.addAction(svg_icon("phone_dev", C["muted"]), "Ekran telefonu", self.mirror_screen)
        m.addAction("Historia", lambda: self.open_main(1))
        m.addAction(svg_icon("dialpad", C["muted"]), "Klawiatura", lambda: self.open_main(2))
        m.addSeparator()
        if DEMO:
            m.addAction("Demo: połączenie przychodzące (F5)", self.demo_call)
            m.addAction("Demo: nowy SMS (F6)", self.sms.demo_incoming)
            m.addSeparator()
        m.addAction("Zakończ", self.qapp.quit)

    def demo_call(self):
        self.tel.demo_incoming(dict(DEMO_PEOPLE)["Celina Wiśniewska"])

    def toggle_route(self):
        on_pc = self.tel.transport.get("State") == "active"

        async def go():
            try:
                if on_pc:
                    await self.tel.audio_to_phone()
                    await asyncio.sleep(1.5)
                    await self.tel.refresh()
                    if self.tel.transport.get("State") == "active":
                        self.notify("Przenoszenie na telefon",
                                    "Telefon nie przejął dźwięku sam. Przełącz audio na ekranie rozmowy w telefonie.")
                else:
                    await self.tel.audio_to_pc()
            except Exception as e:  # noqa: BLE001
                self.notify("PhoneLink – audio", str(e), error=True)
            await self.tel.refresh()
        asyncio.ensure_future(go())

    # --- dane
    def reload_contacts(self):
        self.contacts = load_contacts()
        self.by_key = {}
        for c in self.contacts:
            if c["key"] and c["has_name"]:
                self.by_key.setdefault(c["key"], c["name"])
        if hasattr(self, "main") and self.main.isVisible() and self.main.stack.currentIndex() == 0:
            self.main.filter()

    def name_for(self, number):
        return self.by_key.get(num_key(number), "") if number else ""

    def notify(self, title, text, error=False):
        self.tray.showMessage(title, text, QSystemTrayIcon.Warning if error else QSystemTrayIcon.Information, 6000)

    # --- akcje
    def dial(self, number):
        number = clean_number(number)
        if number:
            self.tel.run(self.tel.dial(number))

    def open_thread(self, t):
        self.open_main(3)
        self.main.messages.open_thread(t)

    def open_sms(self, number, name=""):
        number = clean_number(number)
        if not number:
            return
        t = self.sms.thread_for(number)
        if t is not None:
            self.open_thread(t)
            return
        d = SmsDialog(self, number, name or self.name_for(number))
        d.show()
        d.raise_()
        d.activateWindow()
        d.text.setFocus()

    def set_mute(self, on):
        self.muted = on
        asyncio.ensure_future(set_mic_mute(on))

    # --- zdarzenia
    def on_changed(self):
        self.main.update_status()
        n = len(self.tel.calls)
        tip = self.status_text(long=True)
        if self.connecting and not self.tel.ags:
            tip = self.connect_step or "Łączenie…"
        if n:
            tip = f"Rozmowa w toku ({n})\n" + tip
        if self.missed:
            tip += f"\nNieodebrane: {self.missed}"
        self.tray.setToolTip("PhoneLink\n" + tip)
        self.tray.setIcon(self.tray_icon())
        if self.tel.address and self.state.get("last_address") != self.tel.address:
            self.state["last_address"] = self.tel.address
            self.save_state()
        if not self.tel.calls and self.tel.transport.get("RejectSCO"):
            self.tel.run(self.tel.set_reject_sco(False))
        if not self.tel.calls and self.muted:
            self.set_mute(False)
        for nid, path in list(self.call_notifs.items()):
            if self.tel.calls.get(path, {}).get("State") not in ("incoming", "waiting"):
                self.call_notifs.pop(nid, None)
                asyncio.ensure_future(self._close_notif(nid))

    def on_incoming(self, path):
        props = self.tel.calls.get(path, {})
        num = props.get("LineIdentification", "")
        who = props.get("Name") or self.name_for(num) or num or "Nieznany numer"
        body = f"{who}\n{num}" if who != num and num else who
        asyncio.ensure_future(self._notify_call(path, body))
        self.callwin.refresh()
        self.callwin.raise_()
        self.callwin.activateWindow()

    async def _notify_call(self, path, body):
        try:
            nid = (await self.tel.call(
                "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications", "Notify", "susssasa{sv}i",
                ["PhoneLink", 0, "call-start", "Połączenie przychodzące", body,
                 ["default", "Pokaż", "answer", "Odbierz", "reject", "Odrzuć"],
                 {"urgency": Variant("y", 2), "desktop-entry": Variant("s", "phonelink"),
                  "x-kde-display-appname": Variant("s", "PhoneLink")}, 0]))[0]
            if self.tel.calls.get(path, {}).get("State") in ("incoming", "waiting"):
                self.call_notifs[nid] = path
            else:
                await self._close_notif(nid)
        except Exception:
            self.notify("Połączenie przychodzące", body.replace("\n", " "))

    async def _close_notif(self, nid):
        try:
            await self.tel.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                                "org.freedesktop.Notifications", "CloseNotification", "u", [nid])
        except Exception:
            pass

    def on_sms(self, m):
        who = ", ".join(self.name_for(a) or a for a in m["addresses"]) or "Nieznany"
        main = self.main
        if main.isVisible() and main.isActiveWindow() and main.stack.currentIndex() == 3 \
                and main.messages.thread == m["thread"]:
            return
        asyncio.ensure_future(self._notify_sms(m["thread"], who, msg_text(m)))

    async def _notify_sms(self, t, who, text):
        try:
            nid = (await self.tel.call(
                "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                "org.freedesktop.Notifications", "Notify", "susssasa{sv}i",
                ["PhoneLink", 0, "mail-message-new", who, text,
                 ["default", "Otwórz", "inline-reply", "Odpowiedz"],
                 {"desktop-entry": Variant("s", "phonelink"),
                  "x-kde-display-appname": Variant("s", "PhoneLink"),
                  "x-kde-reply-placeholder-text": Variant("s", "Odpowiedz…"),
                  "x-kde-reply-submit-button-text": Variant("s", "Wyślij"),
                  "category": Variant("s", "im.received")}, -1]))[0]
            self.sms_notifs[nid] = t
        except Exception:
            self.notify(who, text)

    def on_notif(self, member, body):
        if body and body[0] in self.sms_notifs:
            nid = body[0]
            t = self.sms_notifs[nid]
            if member == "NotificationClosed":
                self.sms_notifs.pop(nid, None)
            elif member == "NotificationReplied" and len(body) > 1 and str(body[1]).strip():
                self.sms_notifs.pop(nid, None)
                txt = str(body[1]).strip()

                async def go():
                    try:
                        await self.sms.reply(t, txt)
                    except Exception as e:  # noqa: BLE001
                        self.notify("Nie udało się wysłać SMS", str(e), error=True)
                asyncio.ensure_future(go())
            elif member == "ActionInvoked":
                self.sms_notifs.pop(nid, None)
                self.open_thread(t)
                asyncio.ensure_future(self._close_notif(nid))
            return
        if not body or body[0] not in self.call_notifs:
            return
        nid = body[0]
        if member == "NotificationClosed":
            self.call_notifs.pop(nid, None)
            return
        path = self.call_notifs.pop(nid)
        key = body[1] if len(body) > 1 else ""
        if key == "answer":
            self.tel.run(self.tel.answer(path))
        elif key == "reject":
            self.tel.run(self.tel.hangup(path))
        else:
            self.callwin.refresh()
            self.callwin.raise_()
            self.callwin.activateWindow()
        asyncio.ensure_future(self._close_notif(nid))

    def on_ended(self, entry):
        self.history.add(entry)
        if entry.get("missed"):
            who = self.name_for(entry["number"]) or entry["number"] or "Nieznany numer"
            self.notify("Nieodebrane połączenie", who)
            self.missed += 1
            self.on_changed()
        if self.main.isVisible() and self.main.stack.currentIndex() == 1:
            self.main.fill_history()

    def on_tray(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            if self.main.isVisible() and self.main.isActiveWindow():
                self.main.hide()
            else:
                self.open_main()

    def open_main(self, page=0, number=""):
        self.reload_contacts()
        if self.tel.bus:
            asyncio.ensure_future(self.tel.sync_contacts())
            QTimer.singleShot(4000, self.reload_contacts)
        self.main.open_page(page, number)

    def handle_command(self, cmd):
        cmd = cmd.strip()
        if cmd.startswith("TEL:"):
            self.open_main(2, cmd[4:])
        elif cmd.startswith("SMS:"):
            self.open_sms(cmd[4:])
        elif cmd == "SHOW":
            self.open_main(0)

    def on_ipc(self):
        sock = self.server.nextPendingConnection()

        def read():
            self.handle_command(bytes(sock.readAll()).decode(errors="ignore"))
            sock.disconnectFromServer()
        if sock.bytesAvailable():
            read()
        else:
            sock.readyRead.connect(read)

    # --- KRunner
    def runner_matches(self, query):
        q = query.strip()
        m = re.match(r"^(zadzwo[nń]|call|tel|dzwo[nń])\s+(.*)$", q, re.I)
        sms = re.match(r"^(sms|smsuj|napisz)\s+(.*)$", q, re.I)
        explicit = bool(m or sms)
        if m:
            q = m.group(2)
        elif sms:
            q = sms.group(2)
        if len(q) < 2:
            return []
        out = []
        digits = re.sub(r"\D", "", q)
        if re.fullmatch(r"[\d\s+*#()\-]{3,}", q):
            num = clean_number(q)
            name = self.name_for(num)
            out.append([f"num|{num}", f"Zadzwoń: {name or num}", "call-start", 70, 0.85,
                        {"subtext": Variant("s", f"PhoneLink · {num}")}])
        fq = fold(q)
        for c in self.contacts:
            if not c["has_name"]:
                continue
            f = c["fold"]
            if f.startswith(fq):
                rel = 0.9
            elif f" {fq}" in f:
                rel = 0.8
            elif fq in f:
                rel = 0.6
            elif digits and len(digits) >= 3 and digits in re.sub(r"\D", "", c["number"]):
                rel = 0.7
            else:
                continue
            out.append([f"c|{c['number']}|{c['name']}", c["name"], "call-start",
                        70 if explicit else 50, rel, {"subtext": Variant("s", f"{c['number']} · Zadzwoń / SMS")}])
            if len(out) >= 10:
                break
        if sms:
            out = [[i + "|sms", t, "mail-message-new", ci, r, p] for i, t, _, ci, r, p in out]
        return out

    def runner_run(self, match_id, action_id):
        parts = match_id.split("|")
        sms_default = parts[-1] == "sms"
        if sms_default:
            parts = parts[:-1]
        num = parts[1] if len(parts) > 1 else ""
        name = parts[2] if len(parts) > 2 else ""
        if action_id == "sms" or (not action_id and sms_default):
            self.open_sms(num, name)
        else:
            self.dial(num)


# ---------------------------------------------------------------- tryb demo
DEMO_PEOPLE = [
    ("Anna Kowalska", "+48 500 000 101"), ("Bartek Nowak", "+48 500 000 102"),
    ("Celina Wiśniewska", "+48 500 000 103"), ("Dawid Wójcik", "+48 500 000 104"),
    ("Ewa Kamińska", "+48 500 000 105"), ("Filip Lewandowski", "+48 500 000 106"),
    ("Gosia Zielińska", "+48 500 000 107"), ("Hubert Szymański", "+48 500 000 108"),
    ("Iza Woźniak", "+48 500 000 109"), ("Jan Dąbrowski", "+48 500 000 110"),
    ("Kuba Kozłowski", "+48 500 000 111"), ("Mama", "+48 500 000 112"),
    ("Tata", "+48 500 000 113"), ("Pizzeria Roma", "+48 22 000 01 14"),
    ("Serwis rowerowy", "+48 22 000 01 15"), ("Przychodnia", "+48 22 000 01 16"),
]


def demo_contacts():
    out = [{"name": n, "number": t, "key": num_key(t), "fold": fold(n), "has_name": True} for n, t in DEMO_PEOPLE]
    out.sort(key=lambda c: fold(c["name"]))
    return out


def demo_photo(w, h):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QLinearGradient, QPolygon
    pm = QPixmap(w, h)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor("#f6a96b"))
    g.setColorAt(1, QColor("#7b5ea7"))
    p.fillRect(pm.rect(), g)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffe08a"))
    p.drawEllipse(int(w * .60), int(h * .16), int(w * .17), int(w * .17))
    p.setBrush(QColor("#3c4f6b"))
    p.drawPolygon(QPolygon([QPoint(0, h), QPoint(int(w * .33), int(h * .42)), QPoint(int(w * .72), h)]))
    p.setBrush(QColor("#22324a"))
    p.drawPolygon(QPolygon([QPoint(int(w * .38), h), QPoint(int(w * .74), int(h * .5)),
                            QPoint(w, int(h * .78)), QPoint(w, h)]))
    p.end()
    return pm


def pixmap_b64(pm):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    pm.save(buf, "JPG", 85)
    return base64.b64encode(bytes(ba)).decode()


async def demo_audio_state(addr):
    sinks = [{"index": 1, "name": "demo.buds", "description": "Słuchawki Bluetooth"},
             {"index": 2, "name": "demo.speakers", "description": "Głośniki laptopa"},
             {"index": 3, "name": "demo.hdmi", "description": "Monitor HDMI"}]
    sources = [{"index": 4, "name": "demo.mic", "description": "Mikrofon laptopa"},
               {"index": 5, "name": "demo.webcam", "description": "Kamera internetowa"}]
    return sinks, sources, [], [], ("demo.buds", "demo.mic")


async def demo_noop(*_a, **_k):
    await asyncio.sleep(0.3)


class DemoTelephony(Telephony):
    async def start(self):
        self.ags = ["/demo/ag1"]
        self.phone_name = "Pixel 8 Pro"
        self.address = "00:11:22:33:44:55"
        self.transport = {"State": "idle", "RejectSCO": False, "Codec": 2}
        self._raw = {}
        self._n = 0
        self._apply()

    async def refresh(self):
        if hasattr(self, "_raw"):
            self._apply()

    def _apply(self):
        calls = {p: dict(v) for p, v in self._raw.items()}
        talking = any(c["State"] == "active" for c in calls.values())
        self.transport["State"] = "active" if talking and not self.transport.get("RejectSCO") else "idle"
        self._update(self.ags, calls)

    def _new(self, number, state):
        self._n += 1
        path = f"/demo/ag1/call{self._n}"
        self._raw[path] = {"LineIdentification": number, "Name": "", "State": state, "Multiparty": False}
        return path

    def _set(self, path, state):
        if path in self._raw:
            self._raw[path]["State"] = state
            self._apply()

    def demo_incoming(self, number):
        self._new(number, "incoming")
        self._apply()

    async def dial(self, number):
        path = self._new(number, "dialing")
        self._apply()
        QTimer.singleShot(1200, lambda: self._set(path, "alerting"))
        QTimer.singleShot(3200, lambda: self._set(path, "active"))

    async def answer(self, path):
        self._set(path, "active")

    async def hangup(self, path):
        self._raw.pop(path, None)
        self._apply()

    async def hangup_all(self):
        self._raw.clear()
        self._apply()

    async def tones(self, digits):
        pass

    async def set_reject_sco(self, on):
        self.transport["RejectSCO"] = bool(on)
        self._apply()

    async def audio_to_phone(self):
        await self.set_reject_sco(True)

    async def audio_to_pc(self):
        await self.set_reject_sco(False)

    async def sync_contacts(self):
        pass

    async def connect_phone(self, prefer=""):
        return self.phone_name

    async def call(self, *args, **kwargs):
        raise RuntimeError("tryb demo")


class DemoSmsStore(SmsStore):
    def set_device(self, path):
        pass

    def _msg(self, t, addr, body, ago_ms, typ, read=1, att=None, notify=False):
        self._uid = getattr(self, "_uid", 0) + 1
        self._add({"event": 1, "body": body, "addresses": [addr], "date": int(time.time() * 1000) - ago_ms,
                   "type": typ, "read": read, "thread": t, "uid": self._uid, "sub": -1,
                   "attachments": att or []}, notify=notify)

    async def load(self):
        if self.threads:
            return
        M, H, D = 60000, 3600000, 86400000
        ppl = dict(DEMO_PEOPLE)
        photo = [{"part": 1, "mime": "image/jpeg", "b64": pixmap_b64(demo_photo(360, 270)), "uid": "demo_photo.jpg"}]
        a, b, mama, jan = ppl["Anna Kowalska"], ppl["Bartek Nowak"], ppl["Mama"], ppl["Jan Dąbrowski"]
        self._msg(1, a, "Hej! Jak tam wyjazd w góry?", D + 3 * H, 2)
        self._msg(1, a, "Bajka, zobacz jaki widok z rana", D + 2 * H, 1, att=photo)
        self._msg(1, a, "Wow, zazdroszczę! Gdzie to dokładnie?", D + 2 * H - 4 * M, 2)
        self._msg(1, a, "Dolina Pięciu Stawów, wyszliśmy o 5 rano 😄", D + H, 1)
        self._msg(1, a, "To widzimy się w piątek na kolacji?", 25 * M, 1, read=0)
        self._msg(2, b, "Gramy dziś wieczorem?", 3 * H, 1)
        self._msg(2, b, "Jasne, o 20 jestem", 2 * H + 50 * M, 2)
        self._msg(3, mama, "Zadzwoń jak będziesz mógł ❤️", 40 * M, 1, read=0)
        self._msg(4, "InPost", "Twoja paczka czeka w Paczkomacie WAW01M. Kod odbioru: 000000.", 5 * H, 1)
        self._msg(5, ppl["Pizzeria Roma"], "Zamówienie przyjęte, dostawa ok. 40 min. Smacznego!", D + 6 * H, 1)
        self._msg(6, jan, "Wysłałem ci plik z prezentacją na maila", 2 * D, 1)
        self._msg(6, jan, "Dzięki, zerknę po obiedzie", 2 * D - 30 * M, 2)
        self.changed.emit()

    async def open_thread(self, t, count=80):
        self.thread_changed.emit(t)

    async def reply(self, t, text):
        await asyncio.sleep(0.6)
        addr = self.threads[t]["addresses"][0]
        self._msg(t, addr, text, 0, 2)
        self.thread_changed.emit(t)
        self.changed.emit()

        def answer():
            self._msg(t, addr, "Super, do zobaczenia! 👍", 0, 1, read=0, notify=True)
            self.thread_changed.emit(t)
            self.changed.emit()
        QTimer.singleShot(2500, answer)

    def demo_incoming(self):
        b = dict(DEMO_PEOPLE)["Bartek Nowak"]
        self._msg(2, b, "Wbijasz? Już czekamy na serwerze 🎮", 0, 1, read=0, notify=True)
        self.thread_changed.emit(2)
        self.changed.emit()

    async def request_attachment(self, att):
        path = DATA_DIR / "demo_photo.jpg"
        demo_photo(1600, 1200).save(str(path), "JPG", 90)
        await asyncio.sleep(0.4)
        self.attachment.emit(str(path), att.get("uid", ""))


def enable_demo():
    global DEMO, DATA_DIR, HISTORY_FILE, STATE_FILE, SCRCPY_LOG, SOCKET_NAME
    global load_contacts, audio_state, move_call_audio, set_mic_mute, send_sms
    import tempfile
    DEMO = True
    DATA_DIR = Path(tempfile.mkdtemp(prefix="phonelink-demo-"))
    HISTORY_FILE = DATA_DIR / "history.json"
    STATE_FILE = DATA_DIR / "state.json"
    SCRCPY_LOG = DATA_DIR / "scrcpy.log"
    SOCKET_NAME = SOCKET_NAME + "-demo"
    load_contacts = demo_contacts
    audio_state = demo_audio_state
    move_call_audio = demo_noop
    set_mic_mute = demo_noop
    send_sms = demo_noop


def demo_setup(app):
    from PySide6.QtGui import QKeySequence, QShortcut
    now = int(time.time())
    ppl = dict(DEMO_PEOPLE)
    app.phone_status = {"name": "Pixel 8 Pro", "charge": 82, "ischarging": False,
                        "cellularnetworkstrength": 4, "cellularnetworktype": "5G"}
    app.history.items = [
        {"number": ppl["Mama"], "dir": "in", "ts": now - 35 * 60, "missed": True, "duration": 0},
        {"number": ppl["Anna Kowalska"], "dir": "out", "ts": now - 2 * 3600, "missed": False, "duration": 252},
        {"number": ppl["Bartek Nowak"], "dir": "in", "ts": now - 5 * 3600, "missed": False, "duration": 723},
        {"number": ppl["Pizzeria Roma"], "dir": "out", "ts": now - 30 * 3600, "missed": False, "duration": 80},
        {"number": ppl["Przychodnia"], "dir": "out", "ts": now - 50 * 3600, "missed": False, "duration": 145},
        {"number": "+48 22 000 09 99", "dir": "in", "ts": now - 52 * 3600, "missed": True, "duration": 0},
        {"number": ppl["Jan Dąbrowski"], "dir": "in", "ts": now - 3 * 86400, "missed": False, "duration": 1312},
    ]
    app.missed = 1
    for key, fn in (("F5", app.demo_call), ("F6", app.sms.demo_incoming)):
        sc = QShortcut(QKeySequence(key), app.main)
        sc.setContext(Qt.ApplicationShortcut)
        sc.activated.connect(fn)
        app._demo_keys = getattr(app, "_demo_keys", []) + [sc]
    app.on_changed()


def main():
    if "--demo" in sys.argv:
        enable_demo()
    cmd = ""
    for a in sys.argv[1:]:
        if re.match(r"^(tel|callto|sip|sms|smsto):", a, re.I):
            kind, num = parse_uri(a)
            cmd = ("SMS:" if kind == "sms" else "TEL:") + num
            break
        if a == "--show":
            cmd = "SHOW"

    sock = QLocalSocket()
    sock.connectToServer(SOCKET_NAME)
    if sock.waitForConnected(300):
        if cmd:
            sock.write(cmd.encode())
        sock.flush()
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return 0

    qapp = QApplication(sys.argv)
    qapp.setApplicationName("PhoneLink")
    qapp.setDesktopFileName("phonelink")
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setStyleSheet(QSS)
    app = App(qapp)

    loop = qasync.QEventLoop(qapp)
    asyncio.set_event_loop(loop)

    async def boot():
        if DEMO:
            await app.tel.start()
            await app.sms.load()
            demo_setup(app)
            app.open_main(0)
            return
        try:
            await app.tel.start()
            app.tel.bus.export("/runner", Runner(app))
            await app.tel.bus.request_name(RUNNER_NAME)
        except Exception as e:  # noqa: BLE001
            app.notify("PhoneLink – błąd D-Bus", str(e), error=True)
        if app.tel.bus:
            await app.tel.sync_contacts()
            QTimer.singleShot(4000, app.reload_contacts)
            asyncio.ensure_future(app.poll_phone_status())
        if cmd:
            app.handle_command(cmd)

    poll = QTimer()
    poll.timeout.connect(lambda: app.tel.bus and asyncio.ensure_future(app.tel.refresh()))
    poll.start(3000)

    with loop:
        loop.create_task(boot())
        loop.run_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
