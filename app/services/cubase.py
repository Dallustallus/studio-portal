"""Import a Cubase 'Plug-in report.txt' into the plug-in catalogue.

The report is fixed-width: the header line gives the column offsets, so we slice
each row by those offsets (plug-in names contain spaces, so splitting won't work).
"""
import json
import re

from ..db import get_db

SECTION_FORMAT = {"VST3 Plug-ins": "VST3", "VST2 Plug-ins": "VST2"}

# Cubase category -> function tag(s) (lower-case)
CATEGORY_TAGS = {
    "dynamics": ["dynamics"],
    "dynamics - multiband": ["dynamics", "multiband"],
    "eq": ["eq"],
    "reverb": ["reverb"],
    "delay": ["delay"],
    "distortion": ["distortion", "saturation"],
    "modulation": ["modulation"],
    "pitch shift": ["pitch"],
    "filter": ["filter"],
    "channel strip": ["channel strip"],
    "mastering": ["mastering"],
    "master": ["mastering"],
    "restoration": ["restoration"],
    "analyzer": ["analyzer"],
    "spatial": ["spatial"],
    "spatial + panner": ["spatial", "panner"],
    "surround": ["surround"],
    "stereo": ["stereo width"],
    "vocals": ["vocal"],
    "guitar": ["guitar"],
    "bass": ["bass"],
    "drums": ["drums"],
    "drum": ["drums"],
    "synth": ["synth"],
    "sampler": ["sampler"],
    "tools": ["utility"],
    "generator": ["generator"],
    "effects": ["multi-fx"],
    "other": [],
    "network": ["utility"],
    "ambisonics": ["spatial"],
    "up-downmix": ["spatial"],
    "studiorack": ["utility"],
}

# Instruments from these vendors default to "synth" when nothing else matches.
INSTRUMENT_VENDORS = {
    "arturia", "native instruments", "refx", "reveal sound", "lennardigital",
    "rob papen", "spectrasonics", "u-he", "xfer records", "synapse audio",
    "cherry audio", "vengeance", "tracktion", "dance diamond digital",
    "elementary sounds", "scaler music", "ujam",
}

# Exact / contains product names → tags (checked case-insensitively against the name).
# More specific than regex rules; great for well-known tools with opaque names.
KNOWN_PRODUCTS = [
    # Soundtoys
    ("decapitator", ["distortion", "saturation"]),
    ("devil-loc", ["dynamics", "compressor"]),
    ("devilloc", ["dynamics", "compressor"]),
    ("filterfreak", ["filter"]),
    ("crystallizer", ["delay", "pitch"]),
    ("echoboy", ["delay"]),
    ("primaltap", ["delay"]),
    ("littleprimaltap", ["delay"]),
    ("radiator", ["saturation", "eq"]),
    ("littleradiator", ["saturation", "eq"]),
    ("microshift", ["spatial", "modulation"]),
    ("littlemicroshift", ["spatial", "modulation"]),
    ("panman", ["panner", "modulation"]),
    ("phasemistress", ["phaser", "modulation"]),
    ("tremolator", ["modulation"]),
    ("littlealterboy", ["pitch", "vocal"]),
    ("sie-q", ["eq"]),
    ("effectrack", ["multi-fx"]),
    # Valhalla
    ("valhallaroom", ["reverb"]),
    ("valhallaplate", ["reverb"]),
    ("valhallavintageverb", ["reverb"]),
    ("valhallasupermassive", ["reverb", "delay"]),
    ("valhalladelay", ["delay"]),
    ("valhallaubermod", ["modulation"]),
    ("valhallafreqecho", ["delay", "modulation"]),
    # Cableguys / Sugar Bytes / glitchy multi-fx
    ("filtershaper", ["filter", "modulation"]),
    ("halftime", ["utility", "time"]),
    ("shaperbox", ["multi-fx", "modulation"]),
    ("volume shaper", ["sidechain", "dynamics"]),
    ("artillery", ["multi-fx"]),
    ("effectrix", ["multi-fx"]),
    ("looperator", ["multi-fx"]),
    ("turnado", ["multi-fx"]),
    ("graindad", ["granular", "multi-fx"]),
    ("wow2", ["filter", "modulation"]),
    ("wow ", ["filter", "modulation"]),
    # sonible / Zynaptiq / Slate / misc
    ("entropyeq", ["eq"]),
    ("proximityeq", ["eq"]),
    ("smarteqlive", ["eq"]),
    ("smarteq", ["eq"]),
    ("freiraum", ["eq", "reverb"]),
    ("fresh air", ["exciter", "eq"]),
    ("intensity", ["exciter", "saturation"]),
    ("balance 1", ["utility", "stereo width"]),
    ("fxeq", ["eq", "multi-fx"]),
    ("kickshaper", ["drums", "transient shaper"]),
    ("voiceassist", ["vocal"]),
    ("re-3er", ["reverb"]),
    ("re-esser", ["de-esser", "vocal"]),
    ("reesser", ["de-esser", "vocal"]),
    ("staccato", ["multi-fx"]),
    ("cq1", ["eq", "dynamics"]),
    ("dq1", ["eq", "dynamics"]),
    ("freeg", ["utility"]),
    ("ultimate-d", ["de-esser"]),
    ("creative filter", ["filter"]),
    ("digital grimebox", ["distortion", "lo-fi"]),
    ("grimebox", ["distortion", "lo-fi"]),
    ("ekko", ["delay"]),
    ("freezr", ["delay", "utility"]),
    ("filter friend", ["filter"]),
    ("hybrid filter", ["filter"]),
    ("wave shifter", ["pitch", "filter"]),
    ("wavebalance", ["utility", "stereo width"]),
    ("glitter", ["modulation", "spatial"]),
    ("rift", ["distortion", "filter"]),
    ("mangler", ["distortion", "multi-fx"]),
    ("ufx-filter", ["filter"]),
    ("loair", ["bass", "spatial"]),
    ("submarine", ["bass", "filter"]),
    ("sub align", ["bass", "utility"]),
    ("oneknob filter", ["filter"]),
    ("oneknob brighter", ["eq", "exciter"]),
    ("oneknob driver", ["distortion", "saturation"]),
    ("oneknob louder", ["dynamics", "limiter"]),
    ("oneknob phatter", ["bass", "eq"]),
    ("oneknob pressure", ["dynamics", "compressor"]),
    ("oneknob wetter", ["reverb"]),
    ("lof i", ["saturation", "lo-fi"]),
    ("lofi space", ["reverb", "lo-fi"]),
    ("retro fi", ["saturation", "lo-fi"]),
    ("x-fdbk", ["feedback", "utility"]),
    ("key detector", ["utility", "analyzer"]),
    ("studio rack", ["utility"]),
    ("studiorack", ["utility"]),
    ("vst connect", ["utility"]),
    ("loopmash", ["multi-fx"]),
    ("loopcloud", ["utility"]),
    ("luma fx", ["multi-fx"]),
    ("absynth", ["synth", "multi-fx"]),
    ("serum", ["synth"]),
    ("omnisphere", ["synth", "multi-fx"]),
    ("cla effects", ["multi-fx", "vocal"]),
    ("cla epic", ["reverb", "delay", "vocal"]),
    ("cla unplugged", ["multi-fx", "guitar"]),
    ("gemstones", ["multi-fx"]),
    ("maserati", ["multi-fx"]),
    ("piano centric", ["eq", "utility"]),
    ("jjp-strings", ["eq"]),
    ("e kramer", ["multi-fx"]),
    ("ekramer", ["multi-fx"]),
    # Instruments (name contains)
    ("bfd", ["drums"]),
    ("nexus", ["synth"]),
    ("vanguard", ["synth"]),
    ("avenger", ["synth"]),
    ("sylenth", ["synth"]),
    ("spire", ["synth"]),
    ("subboombass", ["bass", "synth"]),
    ("collective", ["synth"]),
    ("trident", ["synth"]),
    ("synerator", ["synth"]),
    ("codex", ["synth"]),
    ("element", ["synth"]),
    ("flow motion", ["synth"]),
    ("electric grand", ["piano"]),
    ("electric200", ["piano"]),
    ("electric88", ["piano"]),
    ("scaler", ["utility", "composition"]),
    ("the legend", ["synth"]),
    ("legend hz", ["synth"]),
]

# Name keyword regex → tag. Order matters only for readability.
NAME_RULES = [
    ("compressor", r"comp(?!act|lete|ass|ose|oser|lex|are|ute|uter)|1176|\bla-?[23]a|cla-?[23]a|cla-?76|"
                   r"dbx-?160|api-?2500|rs124|kramer pie|puigchild|\bfet\b|\bvca\b|\bopto\b|pro-c\b|"
                   r"\bmv2\b|squash|pressure"),
    ("limiter", r"limit|maxim[iz]er|\bl[123]\b|\bl316\b|\bl1\+|pro-l|clipper|louder"),
    ("gate", r"\bgate|expander"),
    ("de-esser", r"de-?ess|sibilance|deess"),
    ("transient shaper", r"transient|envelope ?shaper|\bpse\b|kick ?shaper"),
    ("multiband", r"multi-?band|\bmb\b|\bc[46]\b|pro-mb"),
    ("eq", r"\beq\b|equali[sz]|pro-q|pultec|\bq\d\b|\bapi-?5\d\d|eq\+|eqlive|fxeq"),
    ("reverb", r"reverb|verb\b|\bplate\b|\bhall\b|\bspring\b|pro-r\b|\bir-?\d?\b|convolution|supermassive|wetter"),
    ("delay", r"delay|echo|\btap\b"),
    ("saturation", r"satur|\btape\b|\btube\b|exciter|overdrive|\bdrive\b|warm|fuzz|bitcrush|crusher|"
                    r"decapitat|radiator|grime|intensity"),
    ("distortion", r"distort|fuzz|\bamp\b|bitcrush|decapitat|mangler|driver"),
    ("chorus", r"chorus|ensemble|dimension"),
    ("flanger", r"flang"),
    ("phaser", r"phas(er|e)\b|phasemistress"),
    ("pitch correction", r"auto-?tune|melodyne|pitch correct|\bnectar\b"),
    ("pitch", r"pitch|alter ?boy|wave ?shifter|crystallizer"),
    ("vocal", r"\bvox\b|vocal|\bvoice\b|alter ?boy|nectar|throat"),
    ("sidechain", r"side-?chain|duck|lfo ?tool|kickstart|volume ?shaper|trackspacer|gatekeeper|halftime"),
    ("stereo width", r"stereo|width|imager|widener|haas|micro ?shift|pan ?man|balance"),
    ("noise reduction", r"denoise|de-?noise|noise|\bhum\b|declick|de-?click|decrackle|de-?reverb|"
                        r"dereverb|dxsplit|\brx\b|x-?fdbk"),
    ("channel strip", r"channel ?strip|\bconsole\b"),
    ("filter", r"filter|freak|shaper|wow\b"),
    ("modulation", r"modulat|tremolo|uber ?mod|glitter"),
    ("lo-fi", r"lo-?fi|lof\b|retro ?fi|bitcrush"),
    ("exciter", r"excit|fresh air|brighter|intensity"),
    ("multi-fx", r"multi-?fx|effectrix|artillery|turnado|looperator|effect ?rack|gemstones"),
    ("granular", r"grain|granular"),
    ("time", r"half ?time|time ?stretch"),
    ("utility", r"utility|meter|gain|align|detector|connect|studio ?rack|listen"),
    ("analyzer", r"analy[sz]|meter|detector|insight"),
    ("mastering", r"master"),
    # instruments
    ("synth", r"\bsynth|serum|sylenth|spire|nexus|avenger|vanguard|absynth|omnisphere|codex"),
    ("piano", r"piano|\bkeys\b|rhodes|wurli|clavinet|e-?piano|electric ?grand|electric\d"),
    ("organ", r"organ|\bb-?3\b"),
    ("strings", r"string|violin|cello|orchestr"),
    ("drums", r"drum|beat|kick|snare|percussion|battery|groove|\bbfd"),
    ("bass", r"\bbass\b|sub\b|submarine|loair|phatter"),
    ("guitar", r"guitar|\bamp\b"),
    ("sampler", r"sampler|kontakt|\bromp"),
    ("composition", r"scaler|chord"),
]
_NAME_RULES = [(t, re.compile(p, re.I)) for t, p in NAME_RULES]
_INSTRUMENT_ONLY = {
    "synth", "piano", "organ", "strings", "drums", "bass", "guitar", "sampler", "composition",
}

CHANNEL_SUFFIX = re.compile(r"\s+(Mono/Stereo|Mono|Stereo|Multi Mono|Multi)$", re.I)

# Every tag the auto-tagger can emit (used so rebuild keeps hand-written custom tags).
AUTO_VOCAB = sorted({
    *CATEGORY_TAGS.keys(),
    *(t for t, _ in NAME_RULES),
    *(t for tags in (v for v in CATEGORY_TAGS.values()) for t in tags),
    *(t for _, tags in KNOWN_PRODUCTS for t in tags),
    "multi-fx", "lo-fi", "exciter", "granular", "time", "composition", "feedback", "panner",
    "spatial", "surround", "utility", "effects",
})


def _dedupe(tags: list[str]) -> list[str]:
    seen, out = set(), []
    for t in tags:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def auto_tags(name: str, kind: str, categories: list[str], vendor: str = "") -> list[str]:
    tags: list[str] = []
    lname = name.lower()

    for c in categories:
        tags += CATEGORY_TAGS.get(c.lower(), [])

    for needle, product_tags in KNOWN_PRODUCTS:
        if needle in lname:
            tags += product_tags

    for tag, rx in _NAME_RULES:
        if tag in _INSTRUMENT_ONLY and kind != "Instrument":
            continue
        if rx.search(name):
            tags.append(tag)

    # Known instrument houses with opaque product names
    if kind == "Instrument" and not any(t in tags for t in ("synth", "piano", "organ", "strings", "drums", "bass", "guitar", "sampler")):
        if vendor.lower().strip() in INSTRUMENT_VENDORS:
            tags.append("synth")

    # Cubase "Waves" instrument category = Waves instruments
    if kind == "Instrument" and any(c.lower() == "waves" for c in categories) and "synth" not in tags and "piano" not in tags:
        tags.append("synth")

    return _dedupe(tags)


def _section_rows(text: str):
    """Yield (format, header_line, rows) for each plug-in table in the report."""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        title = lines[i].strip()
        if title in SECTION_FORMAT and i + 2 < len(lines):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("Name"):
                j += 1
            if j >= len(lines):
                break
            header = lines[j]
            body = []
            j += 1
            while j < len(lines) and not lines[j].startswith("====="):
                if lines[j].strip():
                    body.append(lines[j])
                j += 1
            yield SECTION_FORMAT[title], header, body
            i = j
        else:
            i += 1


def _columns(header: str):
    names = ["Name", "Vendor", "Type", "Version", "SDK Version", "Architecture", "ASIO Guard", "Instances", "Path"]
    starts = [header.index(n) for n in names]
    return list(zip(names, starts, starts[1:] + [None]))


def decode_report(raw: bytes) -> str:
    """Cubase's report is plain text, but on Windows it may be UTF-8 (with or without BOM) or UTF-16."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if len(raw) > 1 and raw[1:2] == b"\x00":          # UTF-16 LE without a BOM
        return raw.decode("utf-16-le", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def parse_report(text: str) -> dict:
    """Return {(name, vendor): plugin_dict} merging VST3/VST2 + Mono/Stereo variants."""
    plugins: dict[tuple, dict] = {}
    for fmt, header, body in _section_rows(text):
        cols = _columns(header)
        for line in body:
            rec = {n: line[s:e].strip() for n, s, e in cols}
            if not rec["Name"]:
                continue
            parts = [p for p in rec["Type"].split("|") if p]
            lower = [p.lower() for p in parts]
            if "instrument" in lower:
                kind = "Instrument"
            elif "fx" in lower or "spatial" in lower:
                kind = "Effect"
            else:
                kind = "Effect" if fmt else "Other"
            cats = [p for p in parts if p.lower() not in ("fx", "instrument", "nooffline process", "nooflineprocess")]

            name = rec["Name"]
            channel = None
            m = CHANNEL_SUFFIX.search(name)
            if m and len(name) > len(m.group(0)) + 1:
                channel = m.group(1).title()
                name = name[: m.start()]

            key = (name.lower(), rec["Vendor"].lower())
            p = plugins.setdefault(
                key,
                {
                    "name": name, "vendor": rec["Vendor"], "kind": kind, "categories": [],
                    "formats": [], "channels": [], "version": rec["Version"], "path": rec["Path"],
                },
            )
            for c in cats:
                if c not in p["categories"]:
                    p["categories"].append(c)
            if fmt not in p["formats"]:
                p["formats"].append(fmt)
            if channel and channel not in p["channels"]:
                p["channels"].append(channel)
            if fmt == "VST3":
                p["version"], p["path"] = rec["Version"], rec["Path"]
    for p in plugins.values():
        p["tags"] = auto_tags(p["name"], p["kind"], p["categories"], p["vendor"])
    return plugins


def parse_blocklist(text: str) -> list[dict]:
    """Plug-ins Cubase itself refused to load ("Plug-ins that have been added to the blocklist")."""
    out, on = [], False
    for line in text.splitlines():
        if line.startswith("Plug-ins that have been added to the blocklist"):
            on = True
            continue
        if not on:
            continue
        if line.startswith("====="):
            if out:
                break
            continue
        line = line.strip()
        if line:
            path = re.sub(r"\s*\([^)]*\)\s*$", "", line)
            fname = path.replace("\\", "/").rsplit("/", 1)[-1]
            out.append({"name": re.sub(r"\.(vst3|dll)$", "", fname, flags=re.I), "path": path})
    return out


def _fmt_list(v) -> str:
    return ", ".join(v) if v else "none"


def _changes(old: dict, p: dict) -> list[str]:
    """Human-readable differences between the stored row and the report entry."""
    out = []
    if (old["version"] or "") != (p["version"] or ""):
        out.append(f"version {old['version'] or '?'} \u2192 {p['version'] or '?'}")
    old_f, new_f = json.loads(old["formats"] or "[]"), list(p["formats"])
    if sorted(old_f) != sorted(new_f):
        added = [f for f in new_f if f not in old_f]
        gone = [f for f in old_f if f not in new_f]
        if added:
            out.append("now also " + _fmt_list(added))
        if gone:
            out.append("no longer " + _fmt_list(gone))
    if old["kind"] != p["kind"]:
        out.append(f"type {old['kind']} \u2192 {p['kind']}")
    if (old["path"] or "") != (p["path"] or ""):
        out.append("file moved")
    return out


def import_report(text: str, apply: bool = True, filename: str = "") -> dict:
    """Compare a Cubase report with the catalogue and (optionally) apply it.

    Existing plug-ins keep user edits (tags, notes, images, rating ...); only technical fields are
    refreshed. Plug-ins that came from an earlier report but are absent from this one are flagged
    `missing` (never deleted, so notes and images survive an uninstall/reinstall).

    apply=False returns the same summary without touching the database (the "preview").
    """
    parsed = parse_report(text)
    db = get_db()
    existing = {}
    for r in db.execute("SELECT id, name, vendor, kind, version, path, formats, source, missing FROM plugins"):
        existing[(r["name"].lower(), (r["vendor"] or "").lower())] = r

    new, changed, restored, same = [], [], [], 0
    for key, p in parsed.items():
        old = existing.get(key)
        if old is None:
            new.append(p)
            continue
        diff = _changes(old, p)
        if old["missing"]:
            restored.append({"id": old["id"], "name": old["name"], "vendor": old["vendor"]})
        if diff:
            changed.append({"id": old["id"], "name": old["name"], "vendor": old["vendor"], "changes": diff})
        elif not old["missing"]:
            same += 1
    missing = [
        {"id": r["id"], "name": r["name"], "vendor": r["vendor"]}
        for key, r in existing.items()
        if key not in parsed and r["source"] == "cubase" and not r["missing"]
    ]
    already_missing = sum(1 for k, r in existing.items() if k not in parsed and r["source"] == "cubase" and r["missing"])

    if apply:
        for key, p in parsed.items():
            old = existing.get(key)
            if old:
                db.execute(
                    "UPDATE plugins SET version=?, path=?, formats=?, channels=?, kind=?, categories=?, "
                    "missing=0, updated_at=datetime('now') WHERE id=?",
                    (p["version"], p["path"], json.dumps(p["formats"]), json.dumps(p["channels"]),
                     p["kind"], json.dumps(p["categories"]), old["id"]),
                )
            else:
                db.execute(
                    "INSERT INTO plugins (name, vendor, kind, categories, tags, formats, channels, "
                    "version, path, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'cubase')",
                    (p["name"], p["vendor"], p["kind"], json.dumps(p["categories"]), json.dumps(p["tags"]),
                     json.dumps(p["formats"]), json.dumps(p["channels"]), p["version"], p["path"]),
                )
        for m in missing:
            db.execute("UPDATE plugins SET missing=1 WHERE id=?", (m["id"],))

    summary = {
        "found": len(parsed),
        "unchanged": same,
        "new": [{"name": p["name"], "vendor": p["vendor"], "kind": p["kind"]} for p in new],
        "changed": changed,
        "missing": missing,
        "restored": restored,
        "already_missing": already_missing,
        "blocklisted": parse_blocklist(text),
        "applied": apply,
    }
    if apply:
        trimmed = {k: summary[k][:300] for k in ("new", "changed", "missing", "restored", "blocklisted")}
        from . import activity
        activity.log("plugin", "Imported Cubase report", filename or "report",
                     f"{len(new)} new, {len(changed)} changed, {len(missing)} missing", "/plugins/reports#imports")
        db.execute(
            "INSERT INTO import_log (filename, found, added, changed, missing, details) VALUES (?,?,?,?,?,?)",
            (filename[:200], len(parsed), len(new), len(changed), len(missing), json.dumps(trimmed)),
        )
        db.commit()
    # numeric aliases keep older callers (CLI, tests) working
    summary["added"] = len(new)
    summary["updated"] = len(changed)
    return summary


def retag_all(rebuild: bool = True) -> dict:
    """Refresh function tags for every plug-in.

    rebuild=True (default): replace all auto-vocabulary tags with a fresh auto_tags()
    result, but keep any hand-written tags that aren't in the auto vocabulary.
    rebuild=False: only append missing auto tags (legacy behaviour).
    """
    db = get_db()
    vocab = {t.lower() for t in AUTO_VOCAB}
    updated = filled = 0
    still_empty = []
    for r in db.execute(
        "SELECT id, name, vendor, kind, categories, tags FROM plugins"
    ).fetchall():
        old = json.loads(r["tags"] or "[]")
        auto = auto_tags(r["name"], r["kind"], json.loads(r["categories"] or "[]"), r["vendor"] or "")
        if rebuild:
            custom = [t for t in old if t.lower() not in vocab]
            # migrate old "vocals" → "vocal" if user had it as custom somehow
            custom = ["vocal" if t.lower() == "vocals" else t for t in custom]
            new = _dedupe(auto + custom)
        else:
            new = _dedupe(old + [t for t in auto if t not in old])
        # normalize vocals → vocal everywhere
        new = _dedupe(["vocal" if t.lower() == "vocals" else t for t in new])
        if new != old:
            db.execute("UPDATE plugins SET tags = ?, updated_at=datetime('now') WHERE id = ?",
                       (json.dumps(new), r["id"]))
            updated += 1
            if not old and new:
                filled += 1
        if not new:
            still_empty.append(r["name"])
    db.commit()
    return {"updated": updated, "filled": filled, "untagged": len(still_empty), "untagged_names": still_empty[:40]}
