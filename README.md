# PhoneLink

Dzwonienie, SMS-y i ekran telefonu z Androidem prosto z pulpitu KDE Plasma — jak Continuity na Macu albo Phone Link w Windowsie.

<p align="center">
  <img src="docs/kontakty.png" width="24%" alt="Kontakty">
  <img src="docs/wiadomosci.png" width="24%" alt="Wiadomości">
  <img src="docs/historia.png" width="24%" alt="Historia połączeń">
  <img src="docs/klawiatura.png" width="24%" alt="Klawiatura">
</p>
<p align="center">
  <img src="docs/tray.png" width="45%" alt="Menu w zasobniku systemowym">
</p>
<p align="center"><sub>Zrzuty z trybu demo (<code>phonelink.py --demo</code>) — dane są wymyślone.</sub></p>

## Co potrafi

**Rozmowy** (Bluetooth HFP, moduł Telephony w PipeWire)
- dzwonienie z listy kontaktów, historii, klawiatury albo z KRunnera,
- połączenia przychodzące z powiadomieniem Odbierz / Odrzuć i oknem rozmowy na wierzchu,
- dźwięk na słuchawkach lub głośnikach komputera, wybór wyjścia i mikrofonu w trakcie rozmowy,
- przenoszenie rozmowy telefon ⇄ komputer, wyciszanie mikrofonu, tony DTMF,
- historia połączeń z nieodebranymi.

**Wiadomości** (KDE Connect)
- skrzynka SMS z wątkami i rozmową w dymkach, odpowiadanie z komputera,
- zdjęcia z MMS-ów (miniatury w rozmowie, kliknięcie otwiera oryginał),
- powiadomienie o nowym SMS-ie z szybką odpowiedzią.

**Telefon**
- ekran telefonu na komputerze (scrcpy przez Wi-Fi) z obsługą myszą i klawiaturą,
- przycisk „Połącz”, który w razie potrzeby sam włącza Bluetooth w telefonie (przez adb),
- bateria i zasięg telefonu w oknie i w trayu.

**Integracja z KDE**
- ikona w trayu z licznikiem nieodebranych i menu ostatnich połączeń,
- wtyczka KRunnera: `ania`, `zadzwoń jan`, `sms ania`, `600 100 200`,
- obsługa linków `tel:` i `sms:`.

## Wymagania

- KDE Plasma 6, PipeWire z modułem Telephony (testowane na 1.6), WirePlumber,
- KDE Connect sparowany z telefonem (wtyczki: kontakty, SMS, bateria, łączność),
- telefon sparowany z komputerem po Bluetooth z włączonymi „Połączeniami telefonicznymi”,
- Python 3.11+,
- opcjonalnie do ekranu telefonu i włączania Bluetootha: `scrcpy`, `android-tools`
  oraz Debugowanie bezprzewodowe w Opcjach programisty na telefonie.

Przy słuchawkach Bluetooth warto wyłączyć automatyczne przełączanie na profil zestawu
słuchawkowego (inaczej adapter musi obsłużyć dwa połączenia głosowe naraz):

    wpctl settings --save bluetooth.autoswitch-to-headset-profile false

## Instalacja

    git clone https://github.com/xMefjuux/phonelink.git ~/phonelink
    cd ~/phonelink && ./install.sh

Opcjonalnie (Arch / CachyOS):

    sudo pacman -S --needed scrcpy android-tools

Aktualizacja: `cd ~/phonelink && git pull && ./install.sh`

## Tryb demo

    ~/phonelink/venv/bin/python ~/phonelink/phonelink.py --demo

Wymyślone kontakty, SMS-y i historia, F5 — połączenie przychodzące, F6 — nowy SMS.

## Gdzie co leży

- historia połączeń i stan: `~/.local/share/phonelink/`
- kontakty: czytane z `~/.local/share/kpeoplevcard/` (synchronizuje KDE Connect)
- log ekranu telefonu: `~/.local/share/phonelink/scrcpy.log`

## Licencja

MIT
