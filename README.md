# PhoneLink

Dzwonienie i SMS-y z telefonu z Androidem prosto z pulpitu KDE Plasma — jak Continuity na Macu.

- rozmowy przez **Bluetooth HFP** (moduł Telephony w PipeWire) — dźwięk na słuchawkach/głośnikach komputera,
- kontakty, SMS-y, bateria i zasięg przez **KDE Connect**,
- połączenia przychodzące z powiadomieniem Odbierz/Odrzuć,
- historia połączeń, klawiatura z tonami DTMF, wyciszanie mikrofonu,
- wybór wyjścia/mikrofonu i przenoszenie rozmowy telefon ⇄ komputer,
- wtyczka **KRunnera**: `bubu`, `zadzwoń kasia`, `sms kasia`, numer telefonu,
- obsługa linków `tel:` i `sms:`.

## Wymagania

- KDE Plasma 6, PipeWire z modułem Telephony (testowane na 1.6), WirePlumber,
- KDE Connect sparowany z telefonem (wtyczki: kontakty, SMS, bateria, łączność),
- telefon sparowany z komputerem po Bluetooth z włączonymi „Połączeniami telefonicznymi”,
- Python 3.11+.

Przy słuchawkach Bluetooth warto wyłączyć automatyczne przełączanie na profil zestawu
słuchawkowego (inaczej adapter musi obsłużyć dwa połączenia głosowe naraz):

    wpctl settings --save bluetooth.autoswitch-to-headset-profile false

## Instalacja

    git clone git@github.com:xMefjuux/phonelink.git ~/phonelink
    cd ~/phonelink && ./install.sh

Aktualizacja: `cd ~/phonelink && git pull && ./install.sh`

## Gdzie co leży

- historia połączeń: `~/.local/share/phonelink/history.json`
- kontakty: czytane z `~/.local/share/kpeoplevcard/` (synchronizuje KDE Connect)
