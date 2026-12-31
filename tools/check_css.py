#!/usr/bin/env python3
"""Checks for the shared CSS: contrast, and that uniform.css and its Tailwind twin haven't drifted apart.

  python3 tools/check_css.py           fails on anything that isn't in css_known.json
  python3 tools/check_css.py --write   rewrite css_known.json from what's there now. Read the diff before committing

Contrast (WCAG): text and badges need 4.5:1 on every background they're put on, in both themes and every accent
family. Parity: the same tokens with the same values, the same classes, and no var(--name) that isn't defined.
css_known.json holds what fails today. It may only get shorter: a new failure, one that got worse, and one that's
been fixed but is still listed all fail.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOWN = Path(__file__).resolve().parent / "css_known.json"
PLAIN, TAILWIND, ACCENTS = "css/uniform.css", "css/tailwind-components.css", "css/accents.css"
NEED = 4.5
TAILWIND_OWN = {"sr-only", "text-success", "text-info", "text-warning", "text-danger", "h-5", "w-5"}     # utilities it makes itself


def read(name: str) -> str:
    return re.sub(r"/\*.*?\*/", "", (ROOT / name).read_text(encoding="utf-8"), flags=re.S)


# ---------------------------------------------------------------- contrast
def colours(body: str) -> dict:
    return {n: tuple(map(int, v.split())) for n, v in re.findall(r"--([\w-]+):\s*(\d+ \d+ \d+)\s*;", body)}


def themes(css: str) -> dict:
    return {"dark": colours(re.search(r':root, \[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)[1]),
            "light": colours(re.search(r'\[data-theme="light"\]\s*\{(.*?)\}', css, re.S)[1])}


def families(css: str) -> dict:
    out = {}
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        name = re.search(r"\.accent-(\w+)", selector)
        if name:
            out.setdefault(name[1], {})["light" if '"light"' in selector else "dark"] = colours(body)
    return out


def over(top, alpha, under):
    return tuple(t * alpha + u * (1 - alpha) for t, u in zip(top, under))


def light(c):
    return sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
               for w, x in zip((0.2126, 0.7152, 0.0722), (v / 255 for v in c)))


def ratio(a, b):
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def contrast() -> dict:
    """{'dark: faint on bg': 3.2, ...} for every pair the design uses."""
    out = {}
    base, accents = themes(read(PLAIN)), families(read(ACCENTS))
    for theme, t in base.items():
        grounds = {n: t[n] for n in ("bg", "surface", "surface-2")}
        for g, ground in grounds.items():
            for n in ("text", "muted", "faint", "success", "info", "warning", "danger"):
                out[f"{theme}: {n} on {g}"] = ratio(t[n], ground)
            for n in ("success", "info", "warning", "danger"):
                out[f"{theme}: {n} badge on {g}"] = ratio(t[n], over(t[n], 0.15, ground))
            out[f"{theme}: danger button on {g}"] = ratio((255, 255, 255), over(t["danger"], 0.9, ground))
        for family, a in {"violet": base, **accents}.items():
            a = a[theme]
            out[f"{theme}, {family}: button text"] = ratio(a["on-accent"], a["accent"])
            for g, ground in grounds.items():
                out[f"{theme}, {family}: accent on {g}"] = ratio(a["accent"], ground)
                out[f"{theme}, {family}: accent badge on {g}"] = ratio(a["accent"], over(a["accent"], 0.15, ground))
    return {k: int(v * 100) / 100 for k, v in out.items()}      # rounded down: 4.496 isn't 4.5


# ---------------------------------------------------------------- parity
def shared_block(name: str) -> str:
    """The parts that are plain CSS in both files, word for word."""
    m = re.search(r"/\* ==== DU 2\.0 parts.*?end of the DU 2\.0 parts ==== \*/", (ROOT / name).read_text(encoding="utf-8"), re.S)
    return m[0] if m else name


def classes(css: str) -> set:
    names = set()
    for selector in re.findall(r"([^{};]+)\{", css):
        if not selector.strip().startswith("@"):
            names |= set(re.findall(r"\.(-?[A-Za-z_][\w-]*)", selector))
    return names


def undefined(*css: str) -> set:
    """var(--x) with no fallback, where nothing here defines --x."""
    css = "\n".join(css)
    return {n for n in re.findall(r"var\(\s*--([\w-]+)\s*\)", css)} - set(re.findall(r"--([\w-]+)\s*:", css)) \
        - set(re.findall(r"@property\s+--([\w-]+)", css))


def parity() -> dict:
    plain, tw, accents = read(PLAIN), read(TAILWIND), read(ACCENTS)
    shared = re.sub(r"/\*.*?\*/", "", shared_block(PLAIN), flags=re.S)      # says .toast and .tone-*, which aren't in both
    own = lambda css: classes(css.replace(shared, ""))
    a, b = themes(plain), themes(tw)
    return {
        "tokens_differ": sorted(f"{t}: --{n}" for t in a for n in a[t].keys() | b[t].keys() if a[t].get(n) != b[t].get(n)),
        "only_plain": sorted(own(plain) - own(tw) - TAILWIND_OWN),
        "only_tailwind": sorted(own(tw) - own(plain)),
        "undefined_plain": sorted(undefined(plain, accents)),
        "undefined_tailwind": sorted(undefined(tw, accents)),
    }


def main() -> int:
    ratios, drift = contrast(), parity()
    low = {k: v for k, v in sorted(ratios.items()) if v < NEED}
    if sys.argv[1:] == ["--write"]:
        KNOWN.write_text(json.dumps({"contrast": low, **drift}, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"Wrote {KNOWN.name}: {len(low)} contrast, {sum(map(len, drift.values()))} differences.")
        return 0
    known, wrong = json.loads(KNOWN.read_text(encoding="utf-8")), []
    for k, v in low.items():
        was = known["contrast"].get(k)
        if was is None:
            wrong.append(f"{k} is {v}:1 and needs {NEED}:1")
        elif v < was:
            wrong.append(f"{k} got worse: {v}:1, from {was}:1")
    wrong += [f"{k} is fine now: take it out of {KNOWN.name}" for k in known["contrast"] if k not in low]
    for what, now in drift.items():
        wrong += [f"{what}: {n} is new" for n in now if n not in known[what]]
        wrong += [f"{what}: {n} is sorted now: take it out of {KNOWN.name}" for n in known[what] if n not in now]
    if shared_block(PLAIN) != shared_block(TAILWIND):
        wrong.append("the DU 2.0 parts block isn't the same text in both CSS files")
    for line in wrong:
        print("FAIL", line)
    print(f"{len(ratios)} contrast pairs, {len(low)} known to fail; {sum(map(len, drift.values()))} known differences "
          f"between the two CSS files; {len(wrong)} problems.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
