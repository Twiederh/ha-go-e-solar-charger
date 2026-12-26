# go-e Solar Charger (Home Assistant Integration)

Native Home-Assistant-Integration mit fuenf Funktionen rund um
den go-e Charger:

1. **Auto Ladelimit** - stoppt den go-e, sobald das Elektroauto eine
   einstellbare Batterie-Ladung erreicht hat.
2. **PV-Ueberschuss-Freigabe** - schickt die Leistungswerte der Powerwall
   (Solar/Netz/Akku) an den go-e, aber erst, wenn der Akkustand der
   Powerwall eine einstellbare Schwelle erreicht hat (oder die Powerwall
   schon vorher genug ins Netz einspeist).
3. **Guenstigstrom-Laden** (optional) - an Tagen mit schlechter
   Solar-Vorhersage wird die PV-Ueberschuss-Freigabe fuer den ganzen Tag
   pausiert und stattdessen im guenstigen Strompreis-Fenster mit Netzstrom
   geladen - fuer das Auto Ladelimit UND, falls konfiguriert, den Tesla.
   Laedt die Powerwall dabei selbst mit Netzstrom, darf nur eines der
   beiden Fahrzeuge gleichzeitig laden; welches, ist live per
   Prioritaets-Auswahl einstellbar.
4. **Tesla-Ladesteuerung** (optional) - startet/stoppt das Laden eines
   zweiten Fahrzeugs mit eigener Ladeloesung ueber einen einfachen
   Schalter, abhaengig vom Akkustand der Powerwall (und, im
   Guenstigstrom-Fenster, von Funktion 3 mit gesteuert).
5. **Lastverteilung** (ab Werk aus) - laden beide Autos zugleich, teilen sie
   sich den Strom; bei genug PV-Ueberschuss bekommen beide mehr.

Auto, Powerwall und go-e sind bereits als Sensoren in Home Assistant
integriert - diese Integration liest nur davon. Alle Befehle an den go-e
(Stopp/Freigabe sowie die PV-Werte) gehen direkt an dessen lokale HTTP-API,
unabhaengig von Home Assistant.

Nur der go-e selbst ist fest verdrahtet (dessen lokale API). Fuers "Auto
Ladelimit" reicht jedes Elektroauto, das seinen Batteriestand (und
idealerweise Lade-/Verbunden-Status) als Sensor in Home Assistant
bereitstellt - egal ob ueber eine Fahrzeug-Integration, ein anderes
Ladegeraet oder sonstwie. Fuer "PV-Ueberschuss-Freigabe" reicht ebenso
jeder Akku/jedes Speichersystem mit Solar-, Netz-, Batterieleistungs- und
SoC-Sensor - die Powerwall ist hier kein Zwang, nur das, wofuer es gebaut
wurde. (Intern heissen manche Dateien/Klassen noch "zoe"/"controller" o.ae.,
weil das Projekt urspruenglich fuer eine Renault Zoe entstand - das ist
reine Namensgeschichte, die Logik selbst ist markenneutral.)

Beide Autos lassen sich frei benennen (Schritte "Auto Ladelimit" bzw.
"Tesla-Ladesteuerung" unter "Konfigurieren", Felder "Name dieses Autos"/
"Name dieses Fahrzeugs") - der gewaehlte Name erscheint dann ueberall dort,
wo bisher "Auto Ladelimit" bzw. "Tesla" stand: in den Namen aller
zugehoerigen Entitaeten (Zahl, Schalter, Sensor, Tasten), in den Optionen
der Guenstigstrom-Ladepriorisierung und im Klartext-Status des
Guenstigstrom-Ladens. Leer lassen behaelt die bisherigen Standardnamen
("Auto Ladelimit" bzw. "Tesla") bei - bestehende Installationen sind davon
also nicht betroffen.

Eigenstaendiges Zusatzprojekt neben
[go-e-solar-charger](https://github.com/Twiederh/go-e-solar-charger), dem
eigenen Docker-Dashboard/Config-Tool mit direkter Powerwall-Gateway-
Anbindung. Dieses Projekt hier ist die HA-native Variante fuer alle, die
Auto/Powerwall/go-e schon in Home Assistant haben.

## Installation

### Als HACS Custom Repository (empfohlen)

1. HACS oeffnen -> die drei Punkte oben rechts -> **Benutzerdefinierte
   Repositories** (Custom repositories).
2. Als Repository-URL `https://github.com/Twiederh/ha-go-e-solar-charger`
   eintragen, als Kategorie **Integration** waehlen, mit "Hinzufuegen"
   bestaetigen.
3. "go-e Solar Charger" in HACS suchen und installieren.
4. Home Assistant neu starten.

### Manuell

1. Ordner `custom_components/go_e_solar_charger` aus diesem Repository in
   das `custom_components`-Verzeichnis deiner Home-Assistant-Konfiguration
   kopieren.
2. Home Assistant neu starten.

### Einrichtung

1. Einstellungen -> Geraete & Dienste -> Integration hinzufuegen -> "go-e
   Solar Charger" suchen.
2. Schritt "go-e Verbindung": IP-Adresse des go-e sowie optional dessen
   lokalen API-Key. Diese Verbindung wird von beiden Funktionen genutzt.
3. Schritt "Auto Ladelimit":
   - Sensor fuer den Batteriestand des Autos (bei dir z. B.
     `sensor.zoe_batterie_soc`)
   - Sensor/Binary-Sensor, der anzeigt, dass der go-e gerade laedt
   - optional: Sensor/Binary-Sensor "Fahrzeug verbunden" (ohne das wird
     der Ladestatus selbst als Anwesenheits-Ersatz verwendet)
   - Start-Ladelimit in %
4. Schritt "PV-Ueberschuss-Freigabe":
   - Sensor: Solarleistung der Powerwall (W)
   - Sensor: Netzleistung der Powerwall (W)
   - Sensor: Batterieleistung der Powerwall (W)
   - Sensor: Akkustand der Powerwall (%)
   - Start-Schwelle "PV-Freigabe ab Akkustand" in %
   - "PV Sofort-Freigabe ab Einspeisung" in W (Standard 3100) - sobald die
     Powerwall trotz niedrigem Akkustand mehr als das ins Netz einspeist,
     werden die echten Werte trotzdem gesendet
   - "Direkte Steuerung: max. Ladestrom" in A (Standard 16) - nur relevant,
     wenn per `select.<name>_pv_steuerungsmodus` auf "Direkte Steuerung"
     umgeschaltet wird, siehe unten
5. Schritt "Guenstigstrom-Laden" (optional - Felder leer lassen, um das
   Feature vorerst nicht zu nutzen):
   - Sensor: Solar-Vorhersage fuer morgen (kWh)
   - Sensor: aktueller Strompreis (numerischer Sensor, kein
     Binaer-/Target-Rate-Sensor)
   - Schalter: PV-Ueberschussladen am go-e selbst (der Schalter, den auch
     "PV-Ueberschuss-Freigabe" oben ansteuert, z. B.
     `switch.goe_wan_213832_fup`)
   - Vorhersage-Schwelle in kWh (Standard 30)
   - Preis-Schwelle in ct (Standard 20)
6. Schritt "Tesla-Ladesteuerung" (optional - Feld leer lassen, um das
   Feature vorerst nicht zu nutzen):
   - Schalter: Laden des Fahrzeugs (z. B. `switch.tesla_aufladung`)
   - "Laden trotzdem freigeben ab Einspeisung" in W (Standard 1400)

Alle vier Funktionen und die go-e-Verbindung lassen sich spaeter jederzeit
ueber "Konfigurieren" bei der Integration anpassen - auch um
"Guenstigstrom-Laden" oder "Tesla-Ladesteuerung" nachtraeglich zu
aktivieren.

## Erzeugte Entities

### Auto Ladelimit

- `number.<name>_auto_ladelimit` - Ladelimit in %, jederzeit im Dashboard
  aenderbar, bleibt nach einem Neustart erhalten.
- `switch.<name>_auto_ladelimit_aktiviert` - schaltet die automatische
  Ueberwachung an/aus.
- `sensor.<name>_auto_ladelimit_status` - Klartext-Status ("Laedt (62 % /
  Limit 80 %)", "Ladelimit erreicht - Laden gestoppt", "Kein Fahrzeug
  verbunden", ...).
- `button.<name>_laden_jetzt_stoppen` - manueller Sofort-Stopp, unabhaengig
  vom SoC. Praktisch, um die go-e-Verbindung zu testen, ohne auf das echte
  Limit zu warten.

(Diese Namen gelten fuer neu eingerichtete Integrationen mit dem
Standardnamen "Auto" fuer dieses Auto. Bei einem Update von einer aelteren
Version bleiben die Entity-IDs bestehender Entities unveraendert -
`entity_id`s werden bei der Erstanlage vergeben und danach nicht
automatisch umbenannt, nur der angezeigte Name aktualisiert sich. Das gilt
auch, wenn du dem Auto unter "Konfigurieren" nachtraeglich einen eigenen
Namen gibst: die angezeigten Namen ("Zoe Ladelimit" statt "Auto
Ladelimit" usw.) aktualisieren sich sofort, die `entity_id`s bleiben wie
sie sind.)

### PV-Ueberschuss-Freigabe

- `number.<name>_pv_freigabe_ab_akkustand` - Schwelle in %, jederzeit im
  Dashboard aenderbar, bleibt nach einem Neustart erhalten.
- `number.<name>_pv_sofort_freigabe_ab_einspeisung` - Einspeise-Schwelle in
  W, ab der trotz niedrigem Akkustand sofort freigegeben wird, ebenso
  persistent.
- `switch.<name>_pv_freigabe_aktiviert` - schaltet die Funktion an/aus.
- `sensor.<name>_pv_freigabe_status` - Klartext-Status ("PV-Werte gesendet
  (Akkustand 62 % >= 50 %)", "Akkustand 40 % < 50 % - keine PV-Freigabe an
  go-e", "Einspeisung 3500 W > 3100 W trotz Akkustand 30 % < 50 % -
  PV-Werte trotzdem gesendet", "Leistungswerte der Powerwall nicht
  verfuegbar", ...). Zum Nachpruefen, ob die richtigen Werte an den go-e
  gehen, hat dieser Sensor zusaetzliche Attribute (in Home Assistant per
  Klick auf die Entity bzw. unter Entwicklerwerkzeuge -> Zustaende
  sichtbar): `gelesen_solar_w` / `gelesen_netz_w` / `gelesen_akku_w` /
  `gelesen_powerwall_soc` zeigen die zuletzt von den konfigurierten
  Powerwall-Sensoren gelesenen Rohwerte, `gesendet_pPv` / `gesendet_pGrid`
  / `gesendet_pAkku` das tatsaechlich zuletzt an go-e geschickte
  "ids"-Paket (`None`, solange nicht genug Ueberschuss da ist und deshalb
  ueberhaupt nichts gesendet wird - siehe Bugfix v0.8.7 unten) und
  `letzte_uebertragung` den Zeitpunkt der letzten erfolgreichen
  Uebertragung.
- `button.<name>_pv_jetzt_senden` - schickt die aktuell berechneten Werte
  sofort, praktisch zum Testen der go-e-Verbindung, ohne auf die naechste
  Sensor-Aenderung oder den Keep-Alive-Tick zu warten.

### PV Direktsteuerung (Alternative zu PV-Ueberschuss-Freigabe)

Statt `pPv`/`pGrid`/`pAkku` an die eigene PV-Ueberschuss-Logik des go-e zu
schicken, kann die Integration den Ladestrom (Ampere) und die Phasenzahl
(1/3) auch direkt selbst setzen - siehe "Funktionsweise" unten fuer die
Details und wichtige Einschraenkungen. Beide Methoden nutzen dieselbe
Schwelle/Sofort-Freigabe-Schwelle aus "PV-Ueberschuss-Freigabe" oben; nur
eine der beiden steuert den Charger tatsaechlich, umschaltbar per:

- `select.<name>_pv_steuerungsmodus` - "Werte senden (go-e entscheidet)"
  [Standard, bestehende Installationen aendern ihr Verhalten beim Update
  also nicht] oder "Direkte Steuerung (Ampere/Phase)". Wirkt sofort,
  jederzeit im Dashboard umstellbar, bleibt nach einem Neustart erhalten.
- `number.<name>_direkte_steuerung_max_ladestrom` - Ampere-Obergrenze
  (Standard 16 A = 3,7 kW 1-phasig / 11 kW 3-phasig), jederzeit im
  Dashboard aenderbar, bleibt nach einem Neustart erhalten. Die Untergrenze
  liegt fest bei 6 A (Hardware-Minimum von go-e/Fahrzeug).
- `sensor.<name>_pv_direktsteuerung_status` - Klartext-Status ("Laedt
  direkt: 9 A / 3-phasig (Ueberschuss 6000 W)", "Ueberschuss 800 W <
  Minimum 1380 W - keine Ladung", "Wartet - Ladelimit des Fahrzeugs
  aktiv", "Inaktiv (Werte senden aktiv)", "Inaktiv (Direkte Steuerung
  aktiv)" [zeigt der jeweils *inaktive* Modus an seinem eigenen Sensor
  an], ...). Zum Nachpruefen der (teils unsicheren, siehe unten)
  go-e-API-Annahmen hat dieser Sensor dieselben Rohwert-Attribute wie
  "PV-Freigabe Status" oben (`gelesen_solar_w`/`gelesen_netz_w`/
  `gelesen_akku_w`/`gelesen_powerwall_soc`), zusaetzlich
  `berechneter_ueberschuss_w` (die selbst berechnete verfuegbare
  Ueberschussleistung), `ziel_ampere` und `ziel_phasen` (die zuletzt an
  den go-e geschickte Vorgabe), sowie `auto_laedt_wirklich` (`True`/`False`/
  `None` - ob go-e's eigener Ladezustand die Annahme "Auto laedt gerade mit
  dem zuletzt vorgegebenen Strom" bestaetigt, widerlegt oder gerade nicht
  pruefbar ist), `gelesener_goe_ladezustand` (der zugrunde liegende
  go-e-`car`-Rohwert: 0 Unbekannt, 1 Idle, 2 Laedt, 3 Wartet auf Auto,
  4 Fertig, 5 Fehler - siehe "Funktionsweise" unten) und
  `echte_ladeleistung_w` (go-e's live gemessene Ladeleistung in Watt,
  `None` falls gerade nicht abrufbar - siehe Bugfix v0.8.5 unten).
- `button.<name>_direkte_steuerung_jetzt_anwenden` - wendet die aktuelle
  Entscheidung sofort erneut an, praktisch zum Testen der go-e-Verbindung.

### Guenstigstrom-Laden

- `number.<name>_guenstigstrom_solar_schwelle` - Vorhersage-Schwelle in
  kWh, jederzeit im Dashboard aenderbar, bleibt nach einem Neustart
  erhalten.
- `number.<name>_guenstigstrom_preis_schwelle` - Preis-Schwelle in ct,
  ebenso persistent.
- `number.<name>_guenstigstrom_powerwall_ladeleistung_schwelle` - ab
  welcher Ladeleistung (W) die Powerwall als "laedt selbst gerade" gilt
  (Standard 200 W), ebenso persistent.
- `select.<name>_guenstigstrom_ladeprioritaet` - welches Fahrzeug
  weiterlaedt, wenn die Powerwall selbst laedt und nur eines der beiden
  gleichzeitig darf ("Auto zuerst" [Standard] oder "Tesla zuerst" - bzw.
  die frei vergebenen Namen der beiden Autos, siehe oben), jederzeit im
  Dashboard umstellbar und wirkt sofort, auch mitten im laufenden
  Guenstigfenster; bleibt nach einem Neustart erhalten.
- `switch.<name>_guenstigstrom_aktiviert` - schaltet die Funktion an/aus.
  Beim Ausschalten waehrend eines aktiven Guenstigfensters wird die
  Kontrolle sofort an beide Fahrzeuge zurueckgegeben (go-e-Zwangsladen
  beendet, PV-Schalter wieder an, Tesla wieder nach eigener Logik),
  statt bis zum naechsten Fenster zu warten.
- `sensor.<name>_guenstigstrom_status` - Klartext-Status ("Normaler Tag
  (Vorhersage 45.0 kWh >= 30 kWh)", "Guenstigstrom-Tag (...) - wartet auf
  Guenstigfenster", "Guenstigfenster aktiv - Auto Ladelimit und Tesla
  erzwungen", "Guenstigfenster aktiv - Auto Ladelimit erzwungen, Tesla
  pausiert (Powerwall laedt)", "Guenstigfenster aktiv, aber kein Fahrzeug
  verbunden", "Nicht konfiguriert - ...").
- `button.<name>_guenstigstrom_jetzt_testen` - sampelt die Solar-Vorhersage
  sofort neu (statt auf die taegliche Auswertungszeit zu warten) und wendet
  den aktuellen Fenster-Status direkt an - praktisch zum Testen der
  go-e-/Schalter-Verbindung.

Bestehende Installationen ohne die drei neuen Konfigurationsfelder
(Solar-Vorhersage, Strompreis, go-e-PV-Schalter) bleiben beim Update
unveraendert funktionsfaehig: das Feature startet inaktiv mit dem Status
"Nicht konfiguriert - bitte unter 'Konfigurieren' Solar-Vorhersage,
Strompreis und go-e-PV-Schalter angeben." und wird erst nach einem
Durchlauf durch "Konfigurieren" aktiv.

### Tesla-Ladesteuerung

- `number.<name>_tesla_netz_freigabe` - Einspeise-Schwelle in W, ab der das
  Laden trotz niedrigem Akkustand der Powerwall freigegeben wird, jederzeit
  im Dashboard aenderbar, bleibt nach einem Neustart erhalten.
- `switch.<name>_tesla_ladesteuerung_aktiviert` - schaltet die Funktion
  an/aus. Beim Ausschalten, waehrend das Fahrzeug gerade gestoppt ist, wird
  die Freigabe sofort zurueckgegeben, statt es dauerhaft gestoppt zu
  lassen.
- `sensor.<name>_tesla_ladesteuerung_status` - Klartext-Status ("Laden
  freigegeben (Akkustand 62 % >= 50 %)", "Laden freigegeben (Einspeisung
  1500 W >= 1400 W trotz Akkustand 30 % < 50 %)", "Laden gestoppt
  (Akkustand 30 % < 50 %, Einspeisung 200 W < 1400 W)", "Nicht
  konfiguriert - ...").
- `button.<name>_tesla_jetzt_pruefen` - wendet die aktuelle Entscheidung
  sofort erneut an, praktisch zum Testen der Schalter-Verbindung.

Bestehende Installationen ohne das neue Konfigurationsfeld
(Lade-Schalter) bleiben beim Update unveraendert funktionsfaehig: das
Feature startet inaktiv mit dem Status "Nicht konfiguriert - bitte unter
'Konfigurieren' den Tesla-Lade-Schalter angeben." und wird erst nach
einem Durchlauf durch "Konfigurieren" aktiv.

### Lastverteilung (ab Werk aus)

- `switch.<name>_lastverteilung_aktiviert` - schaltet die Funktion ein. Beim
  Ausschalten bekommen go-e und Tesla ihren vorherigen Strom zurueck.
- `number.<name>_lastverteilung_anteil_go_e` / `..._anteil_tesla` - Strom,
  wenn beide laden (Standard 10 A und 8 A, zusammen 12,4 kW dreiphasig).
- `number.<name>_hausanschluss_je_phase` - Absicherung in A. 0 = nicht
  eingetragen, dann wird der Hausanschluss nicht beruecksichtigt.
- `number.<name>_lastverteilung_phasenreserve` - Zuschlag fuer ungleich
  belastete Phasen (Standard 10 A), gilt nur mit eingetragenem Hausanschluss.
- `sensor.<name>_lastverteilung_status` - Klartext, Messwerte als Attribute
  (hoechstens einmal je Minute aufgefrischt, nicht aufgezeichnet).

Einrichtung: unter "Konfigurieren" im Schritt "Tesla-Ladesteuerung" die
Leistungssensoren der anderen Wallboxen und den Ladestrom des Tesla
(`number`-Entity in A) angeben.

## Funktionsweise

### Auto Ladelimit

Reagiert auf Zustandsaenderungen der ausgewaehlten Sensoren (kein Polling).
Sobald der SoC das Limit erreicht oder ueberschreitet, waehrend geladen
wird, schickt die Integration `GET http://<go-e>/api/set?frc=1` (erzwingt
"Aus"). Sinkt der SoC wieder unter das Limit - weil du es hochgesetzt hast,
weil das Fahrzeug abgesteckt wurde, oder die Ueberwachung deaktiviert
wurde - wird `frc=0` (Neutral) gesendet und die normale go-e-Ladelogik
uebernimmt wieder. Die reine Entscheidungslogik steckt in `zoe_logic.py`,
frei von Home-Assistant-Importen, damit sie isoliert testbar ist.

### PV-Ueberschuss-Freigabe

Solange der Akkustand der Powerwall unter der eingestellten Schwelle
liegt, wird gar nichts an den go-e geschickt (siehe Bugfix v0.8.7 unten
fuer die Begruendung). Erreicht oder ueberschreitet der Akkustand die
Schwelle, werden die echten Momentanwerte per `GET
http://<go-e>/api/set?ids={"pPv":...,"pGrid":...,"pAkku":...}` gesendet.

Ausnahme: die Powerwall speist manchmal auch unterhalb ihrer eigenen
Schwelle bereits kraeftig ins Netz ein - typischerweise mittags im Sommer,
damit sie nicht zu lange bei 100 % steht. Ueberschreitet die Einspeisung
die separate "PV Sofort-Freigabe ab Einspeisung"-Schwelle (Standard
3100 W), werden die echten Werte trotzdem gesendet, statt den Ueberschuss
verpuffen zu lassen.

Zusaetzlich zur Akkustand-Schwelle muss die aktuelle Einspeisung auch den
gleichen Mindestwert erreichen, den "PV Direktsteuerung" unten verwendet
(6 A * 230 V = 1380 W) - sonst wird ebenfalls nichts statt der echten
Werte gesendet (siehe Bugfix v0.8.6 unten). Ohne diese Grenze wuerde auch
eine voellig unzureichende Einspeisung (z. B. nur 200 W) als echter Wert
an go-e weitergereicht, und go-es eigener PV-Ueberschuss-Algorithmus laesst
sich darauf nicht verlassen, eine derart geringe Menge von selbst
abzulehnen.

Der go-e erwartet diese Werte mindestens alle 5 Sekunden aktualisiert -
kommt laenger nichts an, geht er davon aus, dass die PV-Quelle weg ist,
und pausiert das Laden als Sicherheitsmassnahme. Deshalb sendet die
Integration nicht nur bei jeder Aenderung der Quell-Sensoren, sondern
zusaetzlich alle 4 Sekunden erneut (`PV_PUSH_KEEPALIVE_INTERVAL_SECONDS`),
auch wenn sich die Werte gar nicht geaendert haben, solange genug
Ueberschuss da ist. Genau diese eingebaute Sicherheitspause ist es auch,
die das Laden tatsaechlich beendet, sobald nicht mehr genug Ueberschuss da
ist (siehe Bugfix v0.8.7) - die Integration greift hierfuer nicht selbst
aktiv per `frc` ein. Die reine Entscheidungslogik steckt in `pv_logic.py`,
frei von Home-Assistant-Importen.

### PV Direktsteuerung

Alternative zur "PV-Ueberschuss-Freigabe" oben (siehe deren Beschreibung
fuer die identische Schwellen-/Sofort-Freigabe-Logik - hier nur die
Unterschiede): statt dem go-e per `ids` die Rohwerte zu schicken und ihn
selbst entscheiden zu lassen, berechnet die Integration Ladestrom (Ampere)
und Phasenzahl (1/3) selbst und setzt sie direkt per `GET
http://<go-e>/api/set?amp=<A>` bzw. `?psm=<0|1|2>`. Verfuegbare
Ueberschussleistung = aktuelle Netzleistung (Einspeisung positiv
gerechnet) - Entladeleistung der Powerwall + der zuletzt selbst vorgegebene Ladestrom (der ja bereits in
der Netzleistung "steckt" - sonst wuerde der Ueberschuss mit jedem
Ladeschritt kleiner statt nur die Verteilung sich aendern). Ab 3 * 6 A *
230 V = 4140 W (abzueglich/zuzueglich eines Hysterese-Puffers von 400 W,
je nachdem ob gerade 1- oder 3-phasig geladen wird, um ein Hin- und
Herschalten an der Grenze zu vermeiden) wird auf 3 Phasen umgeschaltet,
darunter auf 1 Phase; unterhalb von 6 A * 230 V = 1380 W wird das Laden
komplett gestoppt.

**Wichtige Einschraenkung:** anders als "PV-Ueberschuss-Freigabe" (die dem
go-e nur Rohwerte liefert und ihn selbst per `frc` starten/stoppen laesst)
muss dieses Feature `frc` selbst verwalten, da ein fest gesetzter
Ladestrom nicht von selbst stoppt, wenn der Ueberschuss verschwindet. Das
"Auto Ladelimit"-Feature (SoC-basiertes Stoppen) hat dabei immer Vorrang:
ist es gerade aktiv gestoppt, versucht dieses Feature erst gar nicht zu
laden ("Wartet - Ladelimit des Fahrzeugs aktiv"), egal wie viel
Ueberschuss verfuegbar waere.

Ebenfalls wichtig: sobald "Direkte Steuerung" aktiv wird, schaltet die
Integration automatisch auch go-es **eigenen** PV-Ueberschussladen-Schalter
aus (denselben, den auch "Guenstigstrom-Laden" unter
`cheap_goe_pv_switch_entity_id` verwendet - siehe unten; ohne diesen
Schalter konfiguriert entfaellt dieser Teil einfach). Grund: ohne ids-
Push wuerde go-e nach ein paar Sekunden ohne frische Werte annehmen, die
PV-Quelle sei weg, und selbststaendig eingreifen - was genau den amp-/
frc-Vorgaben der Direktsteuerung in die Quere kommen wuerde. Beim
Zurueckschalten auf "Werte senden" wird der Schalter wieder eingeschaltet.
Waehrend ein Guenstigstrom-Tag beide PV-Methoden ohnehin komplett
pausiert, bleibt dieser Schalter dessen eigene Sache (er schaltet ihn fuer
den ganzen Tag aus und am naechsten Mitternacht-Rollover wieder ein, ausser
"Direkte Steuerung" ist zu dem Zeitpunkt der aktive Modus - dann bleibt er
aus, statt sofort wieder mit der Direktsteuerung zu kollidieren).

**Zur Vorsicht:** go-e's eigene API-v2-Dokumentation ist beim Thema
Phasenumschaltung nachweislich unvollstaendig/widerspruechlich (siehe z. B.
die Issues #58 und #30 im offiziellen
[go-eCharger-API-v2](https://github.com/goecharger/go-eCharger-API-v2)-Repo) -
welcher `psm`-Wert genau welchen Modus bedeutet, ist nur mit mittlerer
Sicherheit ermittelt. Deshalb: nach dem ersten Umschalten auf "Direkte
Steuerung" unbedingt per `sensor.<name>_pv_direktsteuerung_status` und
seinen Attributen (`ziel_ampere`/`ziel_phasen`) sowie am Ladegeraet selbst
pruefen, ob die Phasenumschaltung tatsaechlich wie erwartet reagiert,
bevor man sich darauf verlaesst - schlaegt ein Befehl fehl (z. B. weil
`psm` einen falschen Wert bekommt), meldet der go-e das per HTTP-Fehler
zurueck, statt ihn stillschweigend falsch umzusetzen (siehe
`goe_client.py`'s `_set()`). Die reine Entscheidungslogik steckt in
`pv_direct_logic.py`, frei von Home-Assistant-Importen.

**Bugfix (v0.8.2) - falscher/uebertriebener Ueberschuss:** in der Praxis
beobachtet: die Integration merkt sich den zuletzt vorgegebenen Ladestrom
selbst und zaehlt ihn zur Netzleistung dazu, um die tatsaechlich
verfuegbare Gesamtleistung zu berechnen (siehe oben, "abzueglich/
zuzueglich"-Absatz). Haert das Auto aus irgendeinem Grund auf zu laden, den
die Integration nicht selbst veranlasst hat (fertig geladen, abgesteckt,
Ladebefehl kam am Fahrzeug nie an, ...), wurde dieser laengst nicht mehr
zutreffende Ladestrom trotzdem immer weiter draufgerechnet - der
angezeigte Ueberschuss wurde beliebig groesser, ohne je wieder zu sinken
(beobachtet: 16 A/3-phasig angenommen ergab 11 040 W, die zu echten
7400 W Einspeisung addiert als "18 521 W Ueberschuss" angezeigt wurden,
obwohl tatsaechlich nur 7,4 kW ins Netz gingen). Behoben, indem zusaetzlich
go-es eigener Ladezustand (`car`-Feld, siehe `gelesener_goe_ladezustand`
oben) abgefragt wird, sobald die Integration glaubt zu laden: bestaetigt
er "laedt nicht" (Idle/Wartet auf Auto/Fertig/Fehler), wird die Annahme
verworfen und der Ueberschuss auf die echte Einspeisung zurueckgesetzt -
ein fehlgeschlagener/nicht verfuegbarer Statusabruf allein stoppt dagegen
nichts (sonst wuerde ein kurzer Netzwerk-Aussetzer eine an sich intakte
Ladung unterbrechen).

**Bugfix (v0.8.2) - Ueberschuss wird angezeigt, es laedt aber nicht:**
ebenfalls beobachtet, vermutlich dieselbe Ursache: go-es `frc`
("Force State") kann sich offenbar von selbst zuruecksetzen (z. B. nach
Ab-/Wiederanstecken oder einem internen Fehler am Ladegeraet), ohne dass
sich der von der Integration selbst verfolgte Ladestrom/-phase dabei
aendert. Bis zu diesem Fix wurde `frc=On` aber nur beim allerersten Start
gesendet - jede spaetere Anpassung von Ampere/Phase (und auch der
regelmaessige Sicherheits-Re-Send alle 4 Minuten) hat `frc` nie erneut
gesetzt, sodass der Statustext weiterhin "Laedt direkt: ..." anzeigte und
ein plausibler Ueberschuss berechnet wurde, obwohl am Ladegeraet gar
nichts mehr passierte. Sobald der oben beschriebene Ladezustands-Check
"laedt nicht" bestaetigt, sendet die Integration jetzt einmalig zusaetzlich
`frc=On` erneut, um die Ladung tatsaechlich wieder in Gang zu setzen -
einmalig pro erkannter Unterbrechung, nicht bei jeder Auswertung (sonst
wuerde ein wirklich abgestecktes Auto dauerhaft mit Startbefehlen
zugespamt); erst der naechste regelmaessige 4-Minuten-Re-Send versucht es
danach erneut. Der Statustext macht diese Diskrepanz jetzt auch sichtbar
("... - Auto laedt laut go-e-Status nicht, sende Startbefehl erneut"),
statt unveraendert "Laedt direkt" zu behaupten.

**Bugfix (v0.8.3) - Ladung startet trotz allem nicht/bricht sofort wieder
ab:** ebenfalls in der Praxis beobachtet, nachdem obige beiden Fixes fuer
sich allein noch nicht reichten: `psm` (Phasenumschaltung) wurde bis dahin
bei *jeder* Anwendung neu gesendet, auch bei einer reinen
Ampere-Anpassung ganz ohne Phasenwechsel - also bei praktisch jeder
Auswertung, da sich die Einspeiseleistung staendig etwas aendert. Alles
deutet darauf hin, dass go-e jeden `psm`-Befehl als manuellen Eingriff
wertet und dabei die App-seitige Lademodus-Bestaetigung ("Tippe auf
weiter, um mit dem Eco-/Basic-Modus fortzufahren") neu scharf schaltet -
worauf hin nie eine Ladung ueber eine einzelne Auswertung hinaus
ueberleben konnte, obwohl go-e steuerte Ladung ueber die App selbst sofort
normal funktionierte. `psm` wird jetzt nur noch beim allerersten Start
sowie bei einer tatsaechlichen Phasenumschaltung gesendet, nie mehr bei
einer reinen Ampere-Anpassung - nebenbei auch schonender fuer das
Umschaltrelais selbst, das nur eine begrenzte Anzahl Schaltzyklen
vertraegt.

Bestaetigt in der Praxis nach dem Update auf v0.8.3: eine bereits vor dem
Fix haengengebliebene Ladung mit wiederholter go-e-App-Bestaetigung
("Tippe auf weiter, um mit dem Eco-/Basic-Modus fortzufahren") brauchte
noch ein einmaliges manuelles Umschalten in der App, um sich zu loesen -
seitdem startet "Direkte Steuerung" zuverlaessig von selbst, ganz ohne
weiteres manuelles Eingreifen. Zugriffskontrolle ("Frei") und ein
Zeitplan/Ladeplan am go-e waren in diesem Fall nicht die Ursache.

**Bugfix (v0.8.4) - Ladung wird bei sinkendem Ueberschuss nicht reduziert/
gestoppt:** ebenfalls in der Praxis beobachtet, spiegelbildlich zu den
obigen Fixes: sobald diese Funktion glaubt, die Ladung bereits gestoppt zu
haben (Ueberschuss unter das Minimum gefallen, `frc=Off` gesendet), wurde
nie wieder geprueft, ob go-e das tatsaechlich umgesetzt hat. Blieb ein
Stop-Befehl aus welchem Grund auch immer wirkungslos (derselbe
Problemkreis wie ein sich selbst zuruecksetzendes `frc`), zog der go-e
unbemerkt und unbegrenzt weiter Strom aus dem Netz - beobachtet beim
Sonnenuntergang: der Statustext zeigte korrekt "Ueberschuss -2409 W <
Minimum 1380 W - keine Ladung", trotzdem floss die Leistung fuer die Zoe
ungebremst weiter. Der go-e-Ladezustand (`car`-Feld) wird jetzt nicht mehr
nur waehrend einer laufenden Ladung abgefragt, sondern immer, solange
diese Funktion aktiv ist und nicht dem Auto-Ladelimit weicht - bestaetigt
er weiterhin "laedt", obwohl gestoppt werden sollte, wird `frc=Off` erneut
gesendet. Anders als beim `frc=On`-Fix oben nicht nur einmalig, sondern
alle 15 Sekunden erneut, solange die Diskrepanz bestehen bleibt - ein
uebersehener Stop kostet aktiv Geld, ein wiederholtes `frc=Off` ist ein
einfacher, risikoarmer Befehl (anders als `psm`).

**Bugfix (v0.8.5) - Ladung pausiert kurz und laedt danach mit deutlich
mehr als der reale Ueberschuss hergibt:** in der Praxis beobachtet bei
5,6 kW Solarleistung und 1,8 kW Hausverbrauch (also ~3,8 kW echtem
Ueberschuss): der Statustext zeigte "Laedt direkt: 13 A / 3-phasig
(Ueberschuss 9124 W)" - weit mehr, als die PV-Anlage zu diesem Zeitpunkt
hergeben konnte. Ursache ist eine dritte Luecke in derselben "angenommene
Ladeleistung"-Rueckkopplung wie bei den Fixes oben: die zuletzt an den
go-e gesendete Ampere-/Phasenvorgabe wird so lange als tatsaechlich
fliessend angenommen, wie go-e bestaetigt, dass ueberhaupt geladen wird -
ladet das Auto aber (z. B. durch die eigene, mit steigendem Akkustand
flacher werdende Ladekurve nahe voll) tatsaechlich mit *weniger* als
zuletzt vorgegeben, kann eine reine Ja/Nein-Abfrage ("laedt gerade?") das
gar nicht erkennen - nur eine echte Leistungsmessung kann das. Diese
Funktion nutzt daher jetzt, wann immer verfuegbar, go-es eigene live
gemessene Ladeleistung (`nrg`-Statusfeld, Index 11) anstelle der reinen
Ampere-mal-Phasen-Rechnung - dieser konkrete Index wurde nicht einfach aus
der (bei go-e fuer `nrg` unzuverlaessigen, siehe oben) Dokumentation
uebernommen, sondern anhand echter Status-Abfragen dieser Installation
gegengeprueft: er entsprach in jedem gesehenen Fall exakt der Summe der
drei Phasenleistungen (Indizes 7-9), was eine deutlich verlaesslichere
Grundlage ist als der reine Feldname. Ist die Live-Messung gerade nicht
verfuegbar (Netzwerk-Hakler, Feld fehlt/unlesbar), faellt die Funktion
automatisch auf die bisherige Ampere-mal-Phasen-Annahme zurueck, statt die
Ladung deswegen faelschlich zu drosseln oder zu stoppen. Der gemessene
Wert ist jetzt auch als neues Sensor-Attribut `echte_ladeleistung_w`
sichtbar (siehe "Erzeugte Entities" oben).

**Bugfix (v0.8.6) - Laden startet trotz unzureichender PV-Leistung:**
gemeldet fuer "PV-Ueberschuss-Freigabe" (Werte senden): sobald der
Akkustand der Powerwall die eingestellte Schwelle erreichte, wurden die
echten `pPv`/`pGrid`/`pAkku`-Werte an go-e geschickt, ganz gleich wie
gering die tatsaechliche Einspeisung dabei war - selbst 200 W (weit unter
dem, was go-e ueberhaupt sinnvoll zum Laden nutzen kann) wurden
weitergereicht, und go-es eigener PV-Ueberschuss-Algorithmus begann
darauf trotzdem zu laden, statt die zu geringe Menge von selbst
abzulehnen. Die Akkustand-Schwelle war also die einzige Bedingung fuer
"echte Werte senden" - die tatsaechliche Einspeisungshoehe floss gar
nicht in die Entscheidung ein. "PV-Ueberschuss-Freigabe" prueft jetzt
zusaetzlich denselben 1380-W-Mindestwert (6 A * 230 V), den "PV
Direktsteuerung" schon vorher verwendet hat (siehe oben) - erst wenn
*beide* Bedingungen erfuellt sind (Akkustand UND Mindest-Einspeisung),
werden echte Werte gesendet; sonst weiterhin Nullen, exakt wie bei zu
niedrigem Akkustand (siehe Bugfix v0.8.7 unten fuer eine weitere
Verfeinerung davon). "PV Direktsteuerung" hatte diesen Mindestwert bereits
von Anfang an korrekt als eigene Stop-Bedingung implementiert und war von
diesem Bugfix nicht betroffen.

**Bugfix (v0.8.7) - Ladung laeuft trotz gesendeter Nullen einfach weiter:**
gemeldet fuer "PV-Ueberschuss-Freigabe" (Werte senden), unmittelbar nach
v0.8.6: der Sensor zeigte korrekt "Ueberschuss 0 W < Minimum 1380 W ...
keine PV-Freigabe an go-e" und die Nullen wurden auch nachweislich alle
4 Sekunden an go-e gesendet (`gesendet_pPv`/`gesendet_pGrid`/
`gesendet_pAkku` standen auf `0`) - trotzdem lud das Auto munter weiter.
go-es eigener PV-Ueberschuss-Algorithmus behandelt eine frisch gesendete
"0 W Ueberschuss" offenbar einfach wie jeden anderen Ueberschusswert, auf
den er hinregelt (vermutlich nach unten limitiert auf seinen eigenen
Mindest-Ladestrom), statt das als Stoppsignal zu werten - exakt dieselbe
Lektion wie bei allen vorherigen Bugfixes an dieser Stelle: go-es eigene
Logik laesst sich nicht darauf verlassen, sich von selbst vernuenftig zu
verhalten, diesmal auch nicht bei einer explizit gesendeten Null.
Verlaesslich ist dagegen die in `PV_PUSH_KEEPALIVE_INTERVAL_SECONDS`
dokumentierte eigene Sicherheitsfunktion des go-e: bekommt er laenger als
rund 5 Sekunden ueberhaupt keine `ids`-Aktualisierung, geht er davon aus,
dass die PV-Quelle weg ist, und pausiert das Laden von sich aus. Die
Integration sendet daher jetzt bei unzureichendem Ueberschuss (egal ob
wegen zu niedrigem Akkustand oder zu geringer Einspeisung) ueberhaupt
nichts mehr an go-e, statt wie zuvor aktiv Nullen zu schicken, und
verlaesst sich fuer das tatsaechliche Stoppen auf diese eingebaute
Sicherheitspause. Die urspruengliche Befuerchtung, ohne aktives Senden
koennte go-e einfach mit den letzten echten (veralteten) Werten
weiterladen, hat sich damit als unbegruendet erwiesen - genau dafuer gibt
es ja die 5-Sekunden-Zeitueberschreitung.

### Aenderungen in v0.8.8

- **Ladelimit hat jetzt wirklich immer Vorrang:** war das Limit beim Beginn
  des Guenstigfensters schon erreicht, wurde trotzdem `frc=On` gesendet und
  darueber hinaus geladen. Schlug der Stopp-Befehl einmal fehl, wurde er
  nicht wiederholt - jetzt alle 30 Sekunden, bis er ankommt. Faellt der
  "Fahrzeug verbunden"-Sensor kurz aus, bleibt ein aktiver Stopp bestehen.
- **Guenstigstrom-Laden uebersteht Neustarts:** Tagesentscheidung und
  zuletzt gesendeter Befehl werden gespeichert. Vorher konnte ein Neustart
  im Fenster dazu fuehren, dass nach dessen Ende weiter zwangsgeladen wurde.
- **Guenstigstrom-Laden faengt Luecken auf:** fehlgeschlagene Befehle werden
  jede Minute wiederholt, ein erst im Fenster angestecktes Auto wird
  geladen, und eine beim Start noch fehlende Solar-Vorhersage wird
  uebernommen, sobald sie verfuegbar ist.
- **Nur echter PV-Ueberschuss:** was die Powerwall gerade abgibt, wird vom
  Ueberschuss abgezogen - in beiden PV-Modi. Vorher konnte die
  Direktsteuerung die Powerwall bis zur Akkustand-Schwelle ins Auto
  entladen. Der Zielstrom wird ausserdem abgerundet. Kleiner Rest: um
  haeufiges Umschalten zu vermeiden, wird 3-phasig erst 400 W unter dem
  Minimum verlassen.
- **"Werte senden" pendelt nicht mehr:** die eigene Ladeleistung des Autos
  (live vom go-e gelesen) zaehlt zum Ueberschuss dazu. Vorher brach das
  Senden ab, sobald das Auto den Ueberschuss nutzte. Gleiches gilt fuer die
  Sofort-Freigabe-Schwelle.
- **Direktsteuerung verlassen gibt den go-e immer frei**, auch wenn sie das
  Laden zuletzt gestoppt hatte (vorher blieb `frc=Off` stehen).
- Gleichzeitige Sensor-Aenderungen loesen Befehle nur noch einmal aus.
- Die Schritte "Guenstigstrom-Laden" und "Tesla-Ladesteuerung" lassen sich
  bei der Einrichtung jetzt tatsaechlich leer lassen und spaeter leeren.

### Guenstigstrom-Laden

Zwei unabhaengige taegliche Rhythmen steuern dieses Feature:

1. Einmal am Abend (Standard: 20:30 Uhr) wird die aktuelle
   Solar-Vorhersage fuer "morgen" mit der Vorhersage-Schwelle verglichen
   und als "morgen wird ein Guenstigstrom-Tag" zwischengespeichert
   ("gelatcht"). Das ist notwendig, weil sich die Bedeutung eines
   "Vorhersage fuer morgen"-Sensors genau um Mitternacht auf den naechsten
   Tag verschiebt - ein Live-Zugriff waehrend des Guenstigfensters selbst
   waere also nicht sicher.
2. Der Strompreis-Sensor wechselt zwischen einem guenstigen und einem
   teuren Wert. Unterschreitet er die Preis-Schwelle, beginnt das
   Guenstigfenster; ueberschreitet er sie wieder, endet es. In dieser
   Konfiguration faellt der Beginn des Guenstigfensters praktischerweise
   mit Mitternacht zusammen - genau der Moment, in dem die am Vorabend
   gelatchte Entscheidung zur "heutigen" Entscheidung wird.

Die Entscheidung wird gespeichert und gilt nach einem Neustart weiter.
Gibt es noch keine (Erstinstallation, oder Home Assistant war laenger aus),
wird die Solar-Vorhersage sofort abgerufen - bzw. sobald der Sensor
verfuegbar ist - und sowohl als "morgen"- als auch als "heute"-Entscheidung
uebernommen. Der "Guenstigstrom Jetzt testen"-Button uebernimmt die aktuelle
Vorhersage jederzeit manuell fuer beide Tage.

Ist "heute" laut dieser Entscheidung ein Guenstigstrom-Tag, passiert
Folgendes fuer den **ganzen Tag**: der go-e-eigene
PV-Ueberschussladen-Schalter wird ausgeschaltet, die eigene
PV-Ueberschuss-Freigabe dieser Integration sendet ueberhaupt keine Werte
mehr (auch nicht die Sicherheits-Nullen) an den go-e, und die eigene
PV-/Einspeise-Logik der Tesla-Ladesteuerung wird ebenfalls stillgelegt -
ab jetzt steuert ausschliesslich das Guenstigstrom-Laden beide Fahrzeuge.

Im Guenstigfenster wird beim go-e `frc=On` gesetzt, solange ein Fahrzeug
verbunden ist, und beim Verlassen wieder `frc=Neutral`. Gesendet wird nur
bei einer Aenderung oder wenn der letzte Befehl nicht ankam. Hat das
SoC-Ladelimit ("Auto Ladelimit") das Auto gestoppt, sendet dieses Feature
nichts. Ist ein Tesla konfiguriert, wird sein Lade-Schalter beim selben
Fenster-Ein-/Austritt analog ein-/ausgeschaltet.

Laedt die Powerwall dabei selbst mit Netzstrom (Ladeleistung ueber der
"Guenstigstrom Powerwall-Ladeleistung-Schwelle", Standard 200 W - z. B.
bis zu ihrem eigenen Hardware-Limit von 13,5 kW), darf nur eines der
beiden Fahrzeuge gleichzeitig laden, um die Powerwall nicht zusaetzlich zu
belasten: welches, entscheidet die "Guenstigstrom Ladepriorisierung"
(Standard: Auto zuerst, dann Tesla - bzw. die frei vergebenen Namen der
beiden Autos). Beginnt die Powerwall
mitten im Guenstigfenster selbst zu laden, waehrend beide Fahrzeuge
laden, wird das nicht-priorisierte sofort pausiert (`frc=Off` bzw. Tesla-
Schalter aus); stoppt die Powerwall ihr eigenes Laden wieder, laden beide
sofort weiter. Die Prioritaet laesst sich jederzeit live umstellen (auch
mitten im Fenster) - eine Aenderung wendet die neue Prioritaet sofort an,
statt auf die naechste Aenderung zu warten. Ist nur eines der beiden
Fahrzeuge angeschlossen/konfiguriert, betrifft diese Beschraenkung es
nicht - "nur eines gleichzeitig" ergibt nur Sinn, wenn ueberhaupt zwei
Kandidaten da sind. Kann der Akkustand-Sensor der Powerwall nicht gelesen
werden, wird sicherheitshalber angenommen, dass sie laedt (lieber ein
Fahrzeug unnoetig pausiert als ein moegliches Netz-/Hardware-Limit zu
ueberschreiten).

Ist "heute" kein Guenstigstrom-Tag, bleibt alles wie gehabt
(PV-Ueberschuss-Freigabe aktiv, Tesla-Ladesteuerung nach ihrer eigenen
Logik, kein erzwungenes Laden).

Die reine Entscheidungslogik steckt in `cheap_logic.py`, frei von
Home-Assistant-Importen.

### Tesla-Ladesteuerung

**Die tagsueber aktive PV-/Akkustand-Regelung dieser Funktion ist aktuell
deaktiviert** (`tesla_controller.DAYTIME_GATING_ENABLED = False`) - dazu
gleich mehr. Weiterhin aktiv und von dieser Abschaltung unberuehrt ist das
Guenstigstrom-Nachtladen: an einem Guenstigstrom-Tag (siehe oben) wird der
Tesla weiterhin im Guenstigfenster erzwungen geladen bzw. ggf. pausiert,
waehrend die Powerwall selbst laedt.

Urspruenglich gedacht war diese Funktion so: der Tesla hat eine eigene,
solargestuetzte Ladeloesung und sein eigenes Ladelimit
(`number.tesla_ladelimit`, ausserhalb dieser Integration) - hier sollte nur
ein einfacher Schalter (`switch.tesla_aufladung`) an-/ausgestellt werden.
Solange der Akkustand der Powerwall unter der (mit "PV-Ueberschuss-
Freigabe" geteilten, live gelesenen) Schwelle liegt, sollte der Schalter
aus bleiben - ausser die Powerwall speist bereits mindestens die "Laden
trotzdem freigeben ab Einspeisung"-Schwelle (Standard 1400 W) ins Netz ein.

In der Praxis hat sich gezeigt, dass ein einmaliges Ausschalten nicht reicht:
der Tesla kann das Laden trotz ausgeschaltetem Schalter von sich aus wieder
aufnehmen (z. B. ueber sein eigenes Zeitplan-/Smart-Charging). Eine erste
Abhilfe - den Schalter alle paar Minuten erneut zu setzen, auch ohne
Aenderung der Entscheidung (`REASSERT_INTERVAL_SECONDS`, Standard 240 s) -
hat das echte Umschalten zwar korrigiert, dabei aber tatsaechlich
wiederholtes Stoppen/Neustarten des laufenden Ladevorgangs verursacht, statt
nur ein kosmetisches Status-Flackern zu beheben. Das war schlimmer als das
urspruengliche Problem, daher ist die gesamte tagsueber aktive Regelung
vorerst abgeschaltet: der Tesla laedt tagsueber unbeeinflusst von dieser
Integration nach seiner eigenen Logik. Der Mechanismus (inkl. der
Wiederholung) bleibt im Code erhalten (`tesla_logic.py`,
`tesla_controller.py`) und ist ueber die eine Konstante wieder aktivierbar,
falls spaeter ein besserer Ansatz gefunden wird (z. B. beim Tesla selbst
erfragen, ob er tatsaechlich laedt, statt den Schalter blind erneut zu
setzen).

### Lastverteilung

Dieselben Regeln wie die Automation "Power Sharing":

- Laedt nur ein Auto, darf es bis 16 A.
- Laden beide, bekommt jedes seinen Anteil. Deckt der PV-Ueberschuss mehr als
  die Summe der Anteile, steigen beide im selben Verhaeltnis bis je 16 A.
  Entladung des Hausakkus zaehlt nicht als Ueberschuss.
- Mit eingetragenem Hausanschluss begrenzt dieser alles. Reicht es nicht fuer
  beide, haelt die go-e an, der Tesla laedt gedrosselt weiter.
- Gesenkt wird sofort, erhoeht erst nach 60 s, wieder gestartet nach 120 s.

Die uebrigen Funktionen arbeiten unveraendert weiter. Ihre Befehle an die go-e
werden gemerkt und nur so weit durchgelassen, wie gerade erlaubt ist. Ein im
Auto niedriger gewaehlter Ladestrom bleibt unberuehrt.

**Vor dem Einschalten die Automation "Power Sharing" ausschalten**, sonst
setzen beide abwechselnd andere Werte.

Grenzen: Das ist kein Ersatz fuer Sicherungen oder ein zugelassenes
Lastmanagement. Messwerte kommen nur etwa alle 10 s, Befehle koennen verloren
gehen, und ohne laufendes Home Assistant wird nichts begrenzt. Die
Netzleistung ist nur als Summe bekannt, eine einzelne Phase kann staerker
belastet sein. Beginnt der Tesla, waehrend die go-e laedt, liegt die Summe
kurz ueber der Grenze. Gerechnet wird dreiphasig. Die Wechselrichter werden
nicht gesteuert. An echter Hardware noch nicht erprobt.

`tools/trockenlauf.py` rechnet die Verteilung mit den aktuellen Werten durch,
ohne etwas zu senden.

## Getestet, aber nicht an echter Hardware

Gegen einen echten go-e wurde das noch nicht ausprobiert - dafuer hat diese
Session keinen Netzwerkzugriff auf dein Heimnetz. Stattdessen:

- `custom_components/go_e_solar_charger/zoe_logic.py` hat einen
  eigenstaendigen, von Home Assistant unabhaengigen Test mit 13 Szenarien
  (Limit erreichen, Limit anheben waehrend gestoppt, Fahrzeug trennt,
  Deaktivieren waehrend gestoppt, SoC-Sensor kurzzeitig "unavailable", ...).
- `custom_components/go_e_solar_charger/pv_logic.py` ebenso, mit 7
  Szenarien (unter/auf/ueber Schwelle, deaktiviert, SoC nicht verfuegbar,
  einzelne Leistungswerte fehlen, ...).
- `custom_components/go_e_solar_charger/cheap_logic.py` ebenso, mit 20+
  Szenarien (Vorhersage ueber/unter Schwelle, Preis-Uebergaenge, taeglicher
  Rollover in beide Richtungen, Fenster-Ein-/Austritt mit/ohne verbundenes
  Fahrzeug, Powerwall-Ladearbitrierung in beide Prioritaets-Richtungen,
  ...).
- `custom_components/go_e_solar_charger/tesla_logic.py` ebenso (SoC ueber/
  unter Schwelle, Einspeise-Freigabe trotz niedrigem SoC, deaktiviert, SoC
  nicht verfuegbar, ...).
- `tests/test_pv_direct_logic.py` ebenso fuer
  `custom_components/go_e_solar_charger/pv_direct_logic.py`, mit 16
  Szenarien (deaktiviert, Ladelimit des Fahrzeugs aktiv, unter/ueber
  Schwelle, Sofort-Freigabe, zu wenig Ueberschuss, 1-/3-phasiger Start,
  Ampere-Begrenzung, Hysterese in beide Richtungen an der 3-Phasen-Grenze,
  Ampere-Aenderung ohne Phasenwechsel, ...) - separat von den anderen
  `*_logic.py`-Tests, da die Hysterese-/Rundungs-Grenzfaelle hier deutlich
  praeziser als reine Funktionsaufrufe statt ueber die volle
  HA-Integration zu pruefen sind.
- `tests/test_integration.py` baut die komplette Integration (alle vier
  Funktionen) in einer echten (Test-)Home-Assistant-Instanz auf
  (`pytest-homeassistant-custom-component`), simuliert die
  Sensor-Uebergaenge und prueft, dass die richtigen Befehle an einen
  gemockten go-e gehen, inklusive Neustart (Limit/Schwelle/Aktiviert-
  Zustand bleiben erhalten), des kompletten
  Guenstigstrom-Tageszyklus (Abend-Latch -> Mitternacht-Rollover ->
  Fenster-Ende -> naechster Abend-Latch -> naechster Rollover zurueck),
  der PV-Sofort-Freigabe bei hoher Einspeisung, der Tesla-Ladesteuerung
  (SoC- und Einspeise-Bedingungen, Deaktivieren), der Einbindung des Tesla
  in das Guenstigstrom-Laden (beide Fahrzeuge erzwungen, Unterdrueckung
  der eigenen Tesla-Logik, Powerwall-Ladearbitrierung inklusive Umschalten
  der Prioritaet live per Auswahl-Entitaet, Zurueckgeben der Kontrolle an
  beide Fahrzeuge beim Deaktivieren), der Umschaltung zwischen
  "PV-Ueberschuss-Freigabe" und "PV Direktsteuerung" (inklusive sofortiger
  Wirkung, Zurueckgeben der Kontrolle an go-e beim Zurueckschalten, und
  Vorrang des Auto-Ladelimits vor der Direktsteuerung) sowie der Faelle
  einer bestehenden, noch nicht auf die jeweiligen Features konfigurierten
  Installation.

Zum Ausfuehren:

```
pip install pytest pytest-asyncio pytest-homeassistant-custom-component homeassistant tzdata
PYTHONPATH=. pytest tests/
```

Vor dem produktiven Einsatz bitte einmal ueber die "Jetzt"-Buttons
verifizieren, dass der go-e tatsaechlich reagiert.
