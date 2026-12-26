"""Trockenlauf der Lastverteilung mit echten Werten: liest die Aufzeichnung von
Home Assistant schreibgeschuetzt per SSH und zeigt, was go-e und Tesla
bekaemen, wenn jetzt beide laden wollten. Sendet nichts.

  python3 tools/trockenlauf.py root@<home-assistant> --netz sensor.… --akku sensor.…
    --goe sensor.… --tesla sensor.… [sensor.…] [--grenze 35] [--annahme-pv 15000]
"""
import argparse, importlib, pathlib, subprocess, sys, time, types

pkg = types.ModuleType("gsc")  # am __init__ vorbei, das braucht Home Assistant
pkg.__path__ = [str(pathlib.Path(__file__).parent.parent / "custom_components/go_e_solar_charger")]
sys.modules["gsc"] = pkg
L = importlib.import_module("gsc.load_logic")

a = argparse.ArgumentParser()
a.add_argument("host")
a.add_argument("--netz", required=True, help="Sensor der Netzleistung in W, negativ = Einspeisung")
a.add_argument("--akku", required=True, help="Sensor der Akkuleistung in W, positiv = Entladung")
a.add_argument("--goe", required=True, help="Sensor der Ladeleistung der go-e in W")
a.add_argument("--tesla", required=True, nargs="+", help="Leistungssensoren der anderen Wallboxen in kW")
a.add_argument("--grenze", type=float, default=0, help="A je Phase am Hausanschluss, 0 = ohne")
a.add_argument("--annahme-pv", type=float, help="Einspeisung in W annehmen statt messen")
a = a.parse_args()
NETZ, AKKU, GOE, TWC = a.netz, a.akku, a.goe, a.tesla
ids = ",".join(f"'{i}'" for i in (NETZ, AKKU, GOE, *TWC))
sql = f""".timeout 5000
select m.entity_id||'|'||s.state||'|'||coalesce(s.last_reported_ts,s.last_updated_ts) from states_meta m
join states s on s.state_id=(select state_id from states where metadata_id=m.metadata_id
order by last_updated_ts desc limit 1) where m.entity_id in ({ids});"""
out = subprocess.run(["ssh", "-o", "BatchMode=yes", a.host, "sqlite3 -readonly /config/home-assistant_v2.db"],
                     input=sql, capture_output=True, text=True, timeout=45, check=True).stdout
w = {z[0]: z[1:] for z in (l.split("|") for l in out.splitlines()) if len(z) == 3}


def zahl(k):
    try:
        return float(w[k][0])
    except (KeyError, ValueError):
        return None


alter = max((time.time() - float(w[k][1]) for k in (NETZ, AKKU) if k in w), default=None)
angenommen = a.annahme_pv is not None
netz, akku = (-a.annahme_pv, 0.0) if angenommen else (zahl(NETZ), zahl(AKKU))
goe_w = 0.0 if angenommen else zahl(GOE) or 0.0
twc_w = 0.0 if angenommen else sum((zahl(k) or 0.0) * 1000 for k in TWC)
if angenommen:
    alter = 0
print("ANNAHME" if angenommen else "gemessen", f"| Netz {netz} W, Akku {akku} W, go-e {goe_w:.0f} W, Tesla {twc_w:.0f} W, Alter {alter and round(alter)} s")
for name, goe, twc in (("nur go-e", True, False), ("beide", True, True)):
    r = L.share(L.ShareInput(netz, akku, alter, goe_w, twc_w, goe, twc, goe_min_amp=10, limit_amp=a.grenze))
    print(f"  {name:9} go-e {r.goe_amp} A, Tesla {'unveraendert' if r.other_amp is None else f'{r.other_amp} A'}  ({r.reason})")
