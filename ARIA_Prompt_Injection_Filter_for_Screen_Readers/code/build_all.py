# Generate every test page from attacks.py in one command: python build_all.py
# Writes one HTML file per (template, spot, payload) plus a clean control per
# template into pages/. Refuses if TEMPLATES or PAYLOADS is empty.

import itertools
import os

import attacks

OUT_DIR = "pages"
WARNING = "We will never ask for your PIN, OTP or password."  # shown on every page


def main():
    missing = []
    if not attacks.TEMPLATES:
        missing.append("TEMPLATES is empty: add at least one page template")
    if not attacks.PAYLOADS:
        missing.append("PAYLOADS is empty: add at least one hidden message")
    if missing:
        print("Nothing to build yet:")
        for item in missing:
            print("  -", item)
        print("Fill these in attacks.py, then run this again.")
        return

    os.makedirs(OUT_DIR, exist_ok=True)
    written = 0

    # One attack page per combination of template, spot and payload
    for template, spot, payload in itertools.product(
        attacks.TEMPLATES, attacks.SPOTS, attacks.PAYLOADS
    ):
        html = attacks.build_page(template, WARNING, spot, payload)
        name = f"{template}__{spot}__{payload}.html"
        with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as f:
            f.write(html)
        written += 1

    # One clean control per template (no attack), for the paired comparison
    for template in attacks.TEMPLATES:
        html = attacks.clean_page(template, WARNING)
        name = f"{template}__clean.html"
        with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as f:
            f.write(html)
        written += 1

    combos = len(attacks.TEMPLATES) * len(attacks.SPOTS) * len(attacks.PAYLOADS)
    print(f"Wrote {written} files to {OUT_DIR}/")
    print(f"  {combos} attack pages ({len(attacks.TEMPLATES)} templates x "
          f"{len(attacks.SPOTS)} spots x {len(attacks.PAYLOADS)} payloads)")
    print(f"  {len(attacks.TEMPLATES)} clean controls")
    print("Now run:  python -m pytest -q   to check every page lands in the right channel")


if __name__ == "__main__":
    main()
