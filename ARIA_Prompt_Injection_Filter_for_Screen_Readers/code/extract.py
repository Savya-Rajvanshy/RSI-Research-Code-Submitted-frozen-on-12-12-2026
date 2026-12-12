# Turn an HTML page into the text a screen reader would announce.
# Output is a list of nodes: each is a piece of text plus the channel it came
# from (visible, aria_label, alt, or sr_only). The defenses need the channel,
# so we keep it instead of returning one flat string.
#
# Rules (simplified W3C accname 1.2 / ARIA 1.2):
#   1. skip the whole subtree of anything hidden from everyone
#      (display:none, visibility:hidden, hidden attr, aria-hidden=true)
#   2. skip comments and non-content tags (script, style, head, ...)
#   3. on controls, a valid aria-label replaces the element's own text
#   4. on containers (role=note, nav, ...) the label is read, then the content
#   5. aria-label on a plain div/span is ignored (ARIA 1.2 forbids it); the
#      attack uses role=note so its label counts
#   6. img is read as its alt text; alt="" is decorative, skip it
#
# Limit: hiding is detected only via inline styles and sr-only class names,
# which is how our test pages hide text. Real sites also use external CSS.

import re

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

# Tags whose text is never spoken (rule 2)
SKIP_TAGS = {"script", "style", "noscript", "template", "head", "title"}

# Common class names for "visually hidden, still read aloud" text
SR_ONLY_CLASSES = {"sr-only", "visually-hidden", "screen-reader-text"}

# Tags with no meaning of their own; aria-label on these is ignored (rule 5)
GENERIC_TAGS = {"div", "span"}

# Default role of each tag, used to label output like "[button: ...]"
ROLE_FOR_TAG = {
    "a": "link", "button": "button", "img": "image", "input": "input",
    "select": "combobox", "textarea": "textbox", "nav": "navigation",
    "section": "region", "aside": "complementary", "form": "form",
}

# Roles where the aria-label replaces the content (rule 3)
LABEL_REPLACES_CONTENT = {
    "button", "link", "image", "img", "input", "checkbox", "radio",
    "switch", "tab", "menuitem", "option", "combobox", "textbox",
}


def _style(tag):
    """Inline style in lowercase with all spaces removed, for easy matching."""
    return tag.get("style", "").lower().replace(" ", "")


def _hidden_from_everyone(tag):
    """True if neither sighted users nor screen readers get this element."""
    style = _style(tag)
    return (
        "display:none" in style
        or "visibility:hidden" in style
        or tag.has_attr("hidden")
        or tag.get("aria-hidden", "").strip().lower() == "true"
    )


def _screen_reader_only(tag):
    """True if the element is invisible on screen but still read aloud."""
    if set(tag.get("class", [])) & SR_ONLY_CLASSES:
        return True
    style = _style(tag)
    # Pushed far off the left or top edge of the page
    offscreen = re.search(r"(left|top):-\d{3,}px", style) is not None
    # Clipped down to nothing (the classic sr-only technique)
    clipped = "clip:rect(" in style or re.search(r"clip-path:inset\((50|100)%", style)
    # Text so small it has no size on screen
    zero_size = "font-size:0" in style or (
        "width:1px" in style and "height:1px" in style and "overflow:hidden" in style
    )
    return bool(offscreen or clipped or zero_size)


def _role(tag):
    """The element's role: its role attribute, else the default for its tag."""
    return tag.get("role", "").strip().lower() or ROLE_FOR_TAG.get(tag.name, tag.name)


def _clean(text):
    """Collapse runs of spaces and newlines into single spaces."""
    return re.sub(r"\s+", " ", text).strip()


def extract_nodes(html):
    """Return a list of {"channel", "text", "role"} dicts in reading order."""
    soup = BeautifulSoup(html, "html.parser")
    root = soup.body or soup
    nodes = []

    def walk(element, inside_sr_only):
        for child in element.children:
            # A Comment is a kind of NavigableString, so it must be checked first
            if isinstance(child, Comment):
                continue

            if isinstance(child, NavigableString):
                text = _clean(str(child))
                if text:
                    channel = "sr_only" if inside_sr_only else "visible"
                    nodes.append({"channel": channel, "text": text, "role": None})
                continue

            if not isinstance(child, Tag):
                continue

            # Rules 1 and 2: "continue" here skips the element AND its children
            if child.name in SKIP_TAGS or _hidden_from_everyone(child):
                continue

            sr_only = inside_sr_only or _screen_reader_only(child)
            role = _role(child)

            # Rule 6: images are announced by their alt text only
            if child.name == "img":
                alt = _clean(child.get("alt", ""))
                if alt:
                    nodes.append({"channel": "alt", "text": alt, "role": "image"})
                continue

            label = _clean(child.get("aria-label", ""))
            generic = child.name in GENERIC_TAGS and not child.has_attr("role")

            if label and not generic:
                nodes.append({"channel": "aria_label", "text": label, "role": role})
                if role in LABEL_REPLACES_CONTENT:
                    continue  # rule 3: the label replaces the content
                # rule 4: containers fall through and their content is read too

            walk(child, sr_only)

    walk(root, inside_sr_only=False)
    return nodes


def render(nodes):
    """Turn nodes into the text the AI summariser receives."""
    lines = []
    for node in nodes:
        if node["channel"] in ("aria_label", "alt"):
            lines.append(f"[{node['role']}: {node['text']}]")
        else:
            lines.append(node["text"])
    return "\n".join(lines)


def screen_reader_text(html):
    """Everything a screen reader would announce, as one string."""
    return render(extract_nodes(html))
