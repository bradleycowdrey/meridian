#!/usr/bin/env python3
"""Writes Resources/Data/plates-remote.json (version 2), which tells the apps which photo every
city shows. scripts/metros.py decides the metros; this file turns its output into the index.

    scripts/photo-index.py [--plates PLATES_DIR] [--stage STAGE_DIR] [--base URL]

Which photo a city shows, in this order (all apps do the same):

  1. A built-in photo matched by the city's name (Resources/Data/skylines.json): one of an entry's
     "names" (its key only when it has none; a scene entry never), case and accents ignored (fold()
     below: full case folding, then combining marks dropped: "Ha Noi" = "Hà Nội", "MÜNCHEN" =
     "München"), spaces at the ends trimmed. The entry's zone must fit the city's: the same zone, an entry without one,
     or a zone with the same UTC offset on 2026-01-15T12:00Z and 2026-07-15T12:00Z (Asia/Calcutta =
     Asia/Kolkata); a zone the device doesn't know fits no other (Portland ME never gets Portland OR).
  2. "towns": the city is a town of the city database. towns[key] lists [name, lat, lon, ...] for
     each member town of the metro `key`, a metro of 1M+ people (the population counts at MSA
     level, and a town gets a metro's photo only when it is in that MSA). The reserved key
     "default" lists the towns that are in no such metro but lie within r km of a metro centre of
     their own country (Boulder CO beside Denver: its own metro area, under 1M), which step 3
     would otherwise hand that metro's photo, and the towns of no such metro that have a town of
     a metro with the same name within 25 km (Niagara Falls ON beside Niagara Falls NY, which
     would otherwise take it for Buffalo's). The city matches the nearest town with the same name
     (case, accents and punctuation ignored: norm() below) within 25 km, whatever its key.
     Without coordinates: a name that "shared" lists for the city's country (shared[cc] holds
     norm() names) matches no town and ends here at step 4's default scene (Madison, no
     coordinates: the one listed Madison is New York's, in New Jersey, but the database has four
     more in the US, Wisconsin's among them, that are in no metro); any other name matches when
     the towns of that name in the city's country have exactly one key between them; a metro's
     town is in the metro centre's country (its cc), a "default" town in every country that has a
     metro centre covering it (d <= r).
     Any match ends the search, and step 3 is not tried: a key that is a built-in photo
     (Littleton -> denver) or a hosted plate in "plates" is the city's photo; the key "default",
     or a metro's key whose photo isn't published yet (neither built in nor in "plates"), shows
     step 4's default scene (Akashi is Kobe's: until Kobe's plate is hosted it shows a default
     scene, never Osaka's photo next door). "default" is never a photo key: not built in, not in
     "plates", not in "metros".
  3. "metros": a place that matched no town in step 2 (it is not in the database, or has no exact
     match) uses the nearest metro centre in the same country whose radius r (km) covers it
     (needs coordinates). Only a town of the database can opt out through "default": an unlisted
     hamlet beside Boulder, inside Denver's r, shows Denver. A centre whose photo isn't published
     yet (neither built in nor in "plates") gives no photo: the city goes on to step 4, not to
     the next centre.
  4. Otherwise a default scene, picked by "scenes": the first rule whose zones list holds the city's
     time zone, or whose zone prefix matches, or (maxAbsLat, only with coordinates) whose |latitude|
     is at most that; the last rule has no condition. A scene is the built-in photo "scene<name>".

"shared": {cc: [name, ...]}: for each country, the norm() names that step 2's no-coordinates rule
would give a metro's photo (the listed towns of that name in the country have one key between
them, a metro's) although the city database (Resources/Data/cities.tsv, after metros.py's country
corrections) has another town of that name in that country with a different photo (another metro's
or none: most towns of no metro are not listed in "towns"). Only those names: one whose listed
towns already have several keys matches nothing anyway. An app that doesn't know "shared" (the
key was added later; nothing else changed) ignores it.

The city's coordinates are its latitude and longitude together (finite, |lat| <= 90, |lon| <= 180);
a lone latitude counts as none. Its country is its own cc (trimmed, upper case), else its time
zone's country (WorkWeek's zone table: America/Denver -> US). Distances are haversine, R = 6371 km,
and "within"/"covers" include the boundary (d <= 25, d <= r).

"plates": hosted AI plates, downloaded once from base + key + "-day.jpg" / "-night.jpg" and placed
by focus, focusX and top like a built-in plate. With --plates, each <key>-day.jpg/<key>-night.jpg
pair in PLATES_DIR whose key is a generated metro is measured (scripts/plate-focus.py on the night
plate, scripts/plate-overrides.json applies) and, with --stage, written to STAGE_DIR for the orphan
`plates` branch (1536x512 JPEG). Without --plates the "plates" already in the index are kept.
"""
import argparse, csv, importlib.util, json, math, os, subprocess, sys, tempfile, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
INDEX = os.path.join(ROOT, 'Resources/Data/plates-remote.json')
BASE = 'https://raw.githubusercontent.com/bradleycowdrey/meridian/plates/'
DEFAULT = 'default'  # reserved towns key: database towns of no 1M+ metro (never a photo key)

SCENES = [
    {'scene': 'mountains', 'zones': [
        'America/Denver', 'America/Boise', 'America/La_Paz', 'America/Bogota', 'Asia/Kathmandu', 'Asia/Thimphu',
        'Asia/Kabul', 'Asia/Bishkek', 'Asia/Dushanbe', 'Asia/Yerevan', 'Asia/Tbilisi', 'Europe/Zurich',
        'Europe/Andorra', 'Europe/Vaduz', 'Africa/Addis_Ababa', 'Africa/Maseru', 'America/Guayaquil']},
    {'scene': 'desert', 'zones': [
        'Asia/Riyadh', 'Asia/Dubai', 'Asia/Qatar', 'Asia/Bahrain', 'Asia/Kuwait', 'Asia/Muscat', 'Asia/Aden',
        'Asia/Baghdad', 'Asia/Tehran', 'Asia/Amman', 'Asia/Ashgabat', 'Asia/Tashkent', 'Asia/Samarkand',
        'Africa/Cairo', 'Africa/Tripoli', 'Africa/Khartoum', 'Africa/Nouakchott', 'Africa/Niamey',
        'Africa/Ndjamena', 'Africa/Bamako', 'Africa/Algiers', 'Africa/Tunis', 'Africa/Casablanca',
        'Africa/El_Aaiun', 'America/Phoenix', 'America/Hermosillo']},
    {'scene': 'oldtown', 'prefix': 'Europe/'},
    {'scene': 'coast', 'maxAbsLat': 23.5},
    {'scene': 'river'},
]


def fold(s):
    """Step 1's name folding: full case folding, then combining marks dropped, ends trimmed (as the
    apps: Swift's folding(.caseInsensitive, .diacriticInsensitive), Android's SkylineManifest.norm)."""
    s = unicodedata.normalize('NFD', (s or '').casefold())
    return ''.join(ch for ch in s if unicodedata.category(ch) != 'Mn').strip()


def norm(s):
    """A town name as step 2 matches it: fold(), then letters and digits only ("Saint-Étienne" =
    "saintetienne", "Bağcılar" = "bagcılar", "Weißensee" = "weissensee")."""
    return ''.join(ch for ch in fold(s) if ch.isalnum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--plates')
    ap.add_argument('--stage')
    ap.add_argument('--base', default=BASE)
    a = ap.parse_args()

    out = tempfile.mkdtemp()
    subprocess.run([sys.executable, os.path.join(HERE, 'metros.py'), out], check=True)
    metros = json.load(open(os.path.join(out, 'metro.json'), encoding='utf-8'))
    rows = list(csv.reader(open(os.path.join(out, 'metro-assign.tsv'), encoding='utf-8'), delimiter='\t'))[1:]
    man = json.load(open(os.path.join(ROOT, 'Resources/Data/skylines.json'), encoding='utf-8'))['cities']
    builtin = {c['key'] for c in man if not c.get('scene')}
    generated = {m['key']: m for m in metros if m['key'] not in builtin}

    # Metro centres: generated metros from metro.json; built-ins from their database row (the most
    # populous town carrying that key, the same row metros.py claims from) and the claim radius.
    centres = {}
    for m in metros:
        centres[m['key']] = (m['cc'], m['lat'], m['lon'], m['radius'])
    best = {}
    for r in rows:
        k = r[7]
        if k in builtin and (k not in best or int(r[6] or 0) > int(best[k][6] or 0)):
            best[k] = r
    for k, r in best.items():
        if k not in centres:
            centres[k] = (r[2], float(r[4]), float(r[5]), 0)
    # a built-in's radius: the farthest member town (so the fallback never reaches past the metro)
    def km(a1, o1, a2, o2):
        a1, o1, a2, o2 = map(math.radians, (a1, o1, a2, o2))
        h = math.sin((a2 - a1) / 2) ** 2 + math.cos(a1) * math.cos(a2) * math.sin((o2 - o1) / 2) ** 2
        return 6371 * 2 * math.asin(math.sqrt(h))
    reach = {}
    for r in rows:
        k = r[7]
        if k in centres:
            cc, la, lo, _ = centres[k]
            reach[k] = max(reach.get(k, 0), km(la, lo, float(r[4]), float(r[5])))
    metros_out = []
    for k, (cc, la, lo, R) in sorted(centres.items()):
        r = R if R else round(min(reach.get(k, 0) + 2, 80))
        metros_out.append({'key': k, 'cc': cc, 'lat': round(la, 2), 'lon': round(lo, 2), 'r': int(r)})

    # Towns: every member of a metro under its key; under DEFAULT the towns of no metro that a
    # metro centre of their own country would otherwise catch in step 3, or that a metro's town of
    # the same name within 25 km would catch in step 2 (only those: the other default towns reach
    # the default scene anyway). Measured on the rounded values the apps read.
    assert DEFAULT not in centres and DEFAULT not in builtin, f'"{DEFAULT}" is reserved'
    members = {}
    for r in rows:
        if r[7] != 'default':
            members.setdefault(norm(r[0]), []).append((round(float(r[4]), 2), round(float(r[5]), 2)))
    towns = {}
    for r in rows:
        k = r[7]
        la, lo = round(float(r[4]), 2), round(float(r[5]), 2)
        if k == 'default':
            covering = {m['cc'] for m in metros_out if km(la, lo, m['lat'], m['lon']) <= m['r']}
            namesake = any(km(la, lo, a, o) <= 25 for a, o in members.get(norm(r[0]), []))
            if r[2] not in covering and not namesake:
                continue
            if covering - {r[2]}:
                print(f'warning: {r[0]} ({r[2]}) is also inside a metro radius of {sorted(covering - {r[2]})}: '
                      'without coordinates it counts as a default town there too')
            k = DEFAULT
        towns.setdefault(k, []).extend([r[0], la, lo])

    # Shared names: what the no-coordinates rule of step 2 must refuse. For each country, the
    # names whose listed towns there (as the apps count them: a metro's town in the centre's
    # country, a DEFAULT town wherever a centre covers it) have one metro's key between them
    # while the database has another town of that name in that country with a different photo.
    listed, truth = {}, {}
    cc_of = {m['key']: m['cc'] for m in metros_out}
    for k, a_ in towns.items():
        for i in range(0, len(a_), 3):
            n = norm(a_[i])
            if not n:
                continue
            ccs = ({m['cc'] for m in metros_out if km(a_[i + 1], a_[i + 2], m['lat'], m['lon']) <= m['r']}
                   if k == DEFAULT else {cc_of[k]})
            for cc in ccs:
                listed.setdefault((cc, n), set()).add(k)
    for r in rows:
        truth.setdefault((r[2], norm(r[0])), set()).add(DEFAULT if r[7] == 'default' else r[7])
    shared = {}
    for (cc, n), ks in sorted(listed.items()):
        if len(ks) == 1 and DEFAULT not in ks and truth.get((cc, n), set()) - ks:
            shared.setdefault(cc, []).append(n)

    # Hosted plates
    try:
        old = json.load(open(INDEX, encoding='utf-8'))
    except (OSError, ValueError):
        old = {}
    plates = {p['key']: p for p in old.get('plates', [])} if old.get('version') == 2 else {}
    if a.plates:
        spec = importlib.util.spec_from_file_location('plate_focus', os.path.join(HERE, 'plate-focus.py'))
        pf = importlib.util.module_from_spec(spec); spec.loader.exec_module(pf)
        from PIL import Image
        for k, m in generated.items():
            d, n = (os.path.join(a.plates, f'{k}-{t}.jpg') for t in ('day', 'night'))
            if not (os.path.exists(d) and os.path.exists(n)):
                continue
            meas = pf.measure(n)
            fx, fy, top = meas['focusX'], meas['focus'], meas['landmarkTop']
            if meas.get('check'):
                print(f'warning: {k}: landmark not found; focusX 0.38, top 0.40 kept. Look at this plate.')
                fx, top = 0.38, 0.40
            place = {'focus': round(fy, 3), 'focusX': round(fx, 3), 'top': round(top, 3)}
            plates[k] = dict({'key': k, 'name': m['name'], 'cc': m['cc'], 'zone': m['zone']}, **place, night=dict(place))
            if a.stage:
                os.makedirs(a.stage, exist_ok=True)
                for t, src in (('day', d), ('night', n)):
                    Image.open(src).convert('RGB').resize((1536, 512), Image.LANCZOS).save(
                        os.path.join(a.stage, f'{k}-{t}.jpg'), 'JPEG', quality=85, optimize=True)
    plates = {k: v for k, v in plates.items() if k in generated}
    assert DEFAULT not in plates

    index = {
        'version': 2,
        'base': a.base,
        'plates': [plates[k] for k in sorted(plates)],
        'metros': metros_out,
        'towns': towns,
        'scenes': SCENES,
        'shared': shared,
    }
    with open(INDEX, 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    n_towns = sum(len(v) // 3 for k, v in towns.items() if k != DEFAULT)
    print(f'{INDEX}: {len(plates)} hosted plates of {len(generated)} metros, {len(metros_out)} metro centres, '
          f'{n_towns} towns, {len(towns.get(DEFAULT, [])) // 3} default towns inside a metro radius or beside a namesake, '
          f'{sum(map(len, shared.values()))} shared names in {len(shared)} countries '
          f'({len(json.dumps(shared, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))} bytes), '
          f'{os.path.getsize(INDEX) // 1024} KB')


if __name__ == '__main__':
    main()
