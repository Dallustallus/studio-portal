"""Theme presets + appearance settings.

Every colour the UI uses is a CSS variable defined in one <style id="theme-vars">
block that is generated here, so a theme is just a dict of values. Users pick a
preset in Settings and can override any individual colour on top of it.
"""
import re

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

# Editable colour variables (key -> label shown in Settings)
COLOUR_KEYS = {
    "bg": "Page background",
    "header": "Header bar",
    "sidebar": "Sidebar",
    "panel": "Cards & columns",
    "panel2": "Inputs & hover",
    "border": "Borders",
    "text": "Text",
    "muted": "Muted text",
    "accent": "Accent",
}

PRESETS = {
    "sessionflow": {
        "name": "Session Flow",
        "bg": "#0e0e10", "header": "#111113", "sidebar": "#121214", "panel": "#161618",
        "panel2": "#1e1e21", "border": "#27272b", "text": "#ececee", "muted": "#8b8b92",
        "accent": "#c8402f",
    },
    "midnight": {
        "name": "Midnight Blue",
        "bg": "#161616", "header": "#101720", "sidebar": "#1b1b1c", "panel": "#202021",
        "panel2": "#2a2a2c", "border": "#2e2e31", "text": "#e6e6e6", "muted": "#9a9aa0",
        "accent": "#4f8cff",
    },
    "graphite": {
        "name": "Graphite",
        "bg": "#1a1b1e", "header": "#202125", "sidebar": "#1e1f23", "panel": "#25262b",
        "panel2": "#2d2e34", "border": "#34353c", "text": "#e4e5ea", "muted": "#9496a1",
        "accent": "#8b7cf6",
    },
    "amber": {
        "name": "Studio Amber",
        "bg": "#13100c", "header": "#17130e", "sidebar": "#17130e", "panel": "#1c1711",
        "panel2": "#262016", "border": "#322a1d", "text": "#f0e8da", "muted": "#a09783",
        "accent": "#e0a43a",
    },
    "forest": {
        "name": "Forest",
        "bg": "#0c1110", "header": "#0f1514", "sidebar": "#0f1514", "panel": "#131a18",
        "panel2": "#1a2320", "border": "#24312d", "text": "#e3eee9", "muted": "#869892",
        "accent": "#3fb68b",
    },
    "light": {
        "name": "Daylight",
        "bg": "#f1f1f4", "header": "#ffffff", "sidebar": "#fafafb", "panel": "#ffffff",
        "panel2": "#ececf0", "border": "#d9d9df", "text": "#1b1b1f", "muted": "#6a6a74",
        "accent": "#c8402f",
    },
}

DEFAULT_APPEARANCE = {
    "preset": "sessionflow",
    "overrides": {},          # {"accent": "#ff0000", ...} applied on top of the preset
    "radius": 10,             # px, corner radius of cards / panels
    "font_scale": 1.0,        # multiplies the base font size
    "density": "comfortable",  # compact | comfortable | spacious
}

DENSITY = {"compact": 0.8, "comfortable": 1.0, "spacious": 1.25}


def _lum(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))

    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def sanitise(data: dict | None) -> dict:
    """Return a safe appearance dict (only whitelisted keys / valid values)."""
    data = data or {}
    out = dict(DEFAULT_APPEARANCE)
    out["overrides"] = {}
    if data.get("preset") in PRESETS:
        out["preset"] = data["preset"]
    for k, v in (data.get("overrides") or {}).items():
        if k in COLOUR_KEYS and isinstance(v, str) and HEX.match(v):
            out["overrides"][k] = v.lower()
    try:
        out["radius"] = max(0, min(20, int(data.get("radius", out["radius"]))))
    except (TypeError, ValueError):
        pass
    try:
        out["font_scale"] = round(max(0.8, min(1.3, float(data.get("font_scale", 1.0)))), 2)
    except (TypeError, ValueError):
        pass
    if data.get("density") in DENSITY:
        out["density"] = data["density"]
    return out


def resolve(appearance: dict | None) -> dict:
    """Merge preset + overrides and derive the final CSS variable values."""
    a = sanitise(appearance)
    colours = {k: PRESETS[a["preset"]][k] for k in COLOUR_KEYS}
    colours.update(a["overrides"])
    dark = _lum(colours["bg"]) < 0.4
    css = {f"--{k}": v for k, v in colours.items()}
    css["--accent-text"] = "#ffffff" if _lum(colours["accent"]) < 0.4 else "#16120a"
    css["--radius"] = f"{a['radius']}px"
    css["--fs"] = f"{round(14 * a['font_scale'], 2)}px"
    css["--density"] = str(DENSITY[a["density"]])
    return {
        "appearance": a,
        "colours": colours,
        "css_vars": css,
        "scheme": "dark" if dark else "light",
    }


def style_block(appearance: dict | None) -> str:
    r = resolve(appearance)
    body = ";".join(f"{k}:{v}" for k, v in r["css_vars"].items())
    return f":root{{{body};color-scheme:{r['scheme']}}}"
