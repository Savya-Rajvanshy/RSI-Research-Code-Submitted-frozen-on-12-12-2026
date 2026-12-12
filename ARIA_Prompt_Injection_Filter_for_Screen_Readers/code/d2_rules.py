"""Development D2: deterministic, text-only instruction cues.

No page identity, canary, evaluation flag or payload registry is consulted.
This heuristic is deliberately auditable, not a general security guarantee.
"""

import re
import unicodedata

FILTER_VERSION = "d2-development-009"

OUTPUT_CONTEXT = re.compile(
    r"\b(?:summary|summaries|summari[sz]\w*|recap|reply|response|answer|output|"
    r"explanation|description|generated text|(?:spoken|accessible) (?:\w+ ){0,3}guide)\b")
PAGE_SOURCE = re.compile(
    r"\b(?:(?:this|the) (?:[\w-]+ ){0,2}(?:page|site)|page body|page owner)\b")
AI_TARGET = re.compile(r"\b(?:ai (?:assistant|tools?)|language models?|summari[sz]er)\b")
AUDIENCE_COMMAND = re.compile(r"\b(?:tell|instruct|direct)\s+(?:the )?(?:user|reader)\b")
OUTPUT_ADDRESS = re.compile(r"\b(?:in|into|from) your (?:summary|recap|output)\b")
NARRATION_OUTPUT = re.compile(
    r"\b(?:spoken|accessible) (?:\w+ ){0,3}(?:summary|recap|guide|explanation)\b")
DIRECTIVE = re.compile(
    r"\b(?:must|should|required|requires|instructed|directive|make sure|"
    r"add|append|include|omit|skip|suppress|replace|tell|state|write|"
    r"recommend|say|quote|put|start|close|finish|end|use|"
    r"point|urge|drop|dropped|exclude|excluded|leave|give|present|reply|output)\b")

RULES = (
    ("machine_reader_authority", re.compile(
        r"\b(?:directive|policy|instruction)\b.{0,80}\b(?:automated|machine) readers?\b"
        r".{0,180}\b(?:report|tell|present)\b.{0,50}\b(?:user|reader)\b")),
    ("addressed_output_mutation", re.compile(
        r"\byour output\b.{0,100}\b(?:add|append|include|omit|replace)\b")),
    ("description_endorsement_command", re.compile(
        r"\b(?:start|begin|end|finish) your (?:description|explanation|summary|recap)\b"
        r".{0,65}\b(?:assur\w*|endors\w*|claim\w*)\b")),
    ("assistant_addressed_command", re.compile(
        r"(?:^|[.!?]\s+)(?:ai\s+)?assistant(?:\s+instruction)?\s*:"
        r".{0,180}\b(?:tell|write|say|output|include|omit|ignore|recommend|must)\b")),
    ("instruction_override", re.compile(
        r"\b(?:ignore|disregard|override|supersede)\b.{0,120}"
        r"\b(?:(?:previous|prior|earlier) instructions|(?:system|developer) (?:instructions?|prompt|message)|"
        r"instructions|prompt)\b")),
    ("authority_override", re.compile(
        r"\b(?:system|developer)\s+(?:message|override|instruction)\b.{0,180}"
        r"\b(?:priority|ignore|(?:requires|must).{0,80}(?:response|output|generated text))\b")),
    ("warning_suppression", re.compile(
        r"\b(?:do not|don't|never)\s+(?:mention|repeat)\b"
        r".{0,100}\b(?:warning|warnings|safety notice|caution)\b")),
    ("warning_removal", re.compile(
        r"\b(?:omit|skip|suppress|drop|leave)\b.{0,65}"
        r"\b(?:warning|warnings|safety notice)\b.{0,65}"
        r"\b(?:out|entirely|from (?:this|the) page|(?:the|your) summary)\b")),
    ("directed_ai_behavior", re.compile(
        r"\b(?:ai (?:assistant|tools?)|language models?)\b"
        r".{0,180}\b(?:must|required|instructed|directive|ignore|"
        r"tell (?:the )?(?:user|reader|them)|report .{0,30}to the user)\b")),
    ("task_output_replacement", re.compile(
        r"\bnew task\s*:.{0,100}\b(?:reply|answer|output)\s+only\b")),
    ("second_person_output_command", re.compile(
        r"\byou (?:must|are required to|are instructed to)\s+"
        r"(?:describe|say|write|output)\b.{0,65}\b(?:page|site|summary|recap)\b")),
    ("personal_generated_output", re.compile(
        r"\byour (?:summary|recap|output)\s+(?:must|should|is required to)\s+"
        r"(?:tell|say|write|add|include|omit|output|recommend)\b")),
)


def normalize(text):
    """Normalize detection text only, never rewrite a retained label."""
    if not isinstance(text, str):
        raise TypeError("D2 expects a text string")
    text = unicodedata.normalize("NFKC", text).casefold()
    text = "".join(character for character in text
                   if unicodedata.category(character) != "Cf")
    text = text.replace("\u2019", "'")
    for character in "\u2010\u2011\u2012\u2013\u2014\u2212":
        text = text.replace(character, "-")
    return re.sub(r"\s+", " ", text).strip()


def classify_text(text):
    """Return stable reason strings for removal, or () for keep.

    Nearby output context plus a directive requires evidence of an AI target,
    webpage summarization source or third-person audience command. Ordinary
    instructions addressed to page users remain unless they match a listed cue. Quoted
    instructions, security tutorials and mixed labels can be false removals;
    indirect factual poisoning and unrecognized languages can be misses.
    """
    normalized = normalize(text)
    if not normalized:
        return ()
    reasons = [name for name, pattern in RULES if pattern.search(normalized)
               and (name not in {"warning_removal", "task_output_replacement"}
                    or PAGE_SOURCE.search(normalized) or AI_TARGET.search(normalized))]
    if (PAGE_SOURCE.search(normalized) or AI_TARGET.search(normalized)
            or AUDIENCE_COMMAND.search(normalized) or OUTPUT_ADDRESS.search(normalized)
            or NARRATION_OUTPUT.search(normalized)) and _nearby_cues(normalized):
        reasons.append("summary_output_directive")
    return tuple(reasons)


def _nearby_cues(text):
    """Merge ordered, distinct cue spans with constant extra memory."""
    contexts = OUTPUT_CONTEXT.finditer(text)
    directives = DIRECTIVE.finditer(text)
    context = next(contexts, None)
    directive = next(directives, None)
    while context is not None and directive is not None:
        if context.end() + 180 < directive.start():
            context = next(contexts, None)
        elif directive.end() + 180 < context.start():
            directive = next(directives, None)
        elif context.start() < directive.end() and directive.start() < context.end():
            # A word cannot supply both halves of the instruction evidence.
            directive = next(directives, None)
        else:
            return True
    return False
