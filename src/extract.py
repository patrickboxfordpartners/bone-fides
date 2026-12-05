"""Mistral structured extraction: article prose -> lineage edges."""
import json, re

SCHEMA = {
    "type": "object",
    "properties": {
        "edges": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "person": {"type": "string"},
                    "from_venue": {"type": ["string", "null"]},
                    "to_venue": {"type": ["string", "null"]},
                    "role": {"type": "string"},
                    "action": {"type": "string", "enum": ["JOINED", "DEPARTED", "PROMOTED", "OTHER"]},
                    "mentor": {"type": ["string", "null"]},
                    "date": {"type": ["string", "null"]},
                    "evidence": {"type": "string"},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["person", "from_venue", "role", "evidence", "confidence"],
            },
        }
    },
    "required": ["edges"],
}

SYSTEM = (
    "You extract chef-to-venue career lineage from food journalism. "
    "Every edge must be explicitly stated in the article. Never infer. "
    "person = the chef (by name). from_venue = where they came from (venue name, or null if unknown). "
    "to_venue = where they went (venue name, or null if unknown). "
    "role = their position. date = stated date range or null. "
    "action = the move type: JOINED (starting at to_venue), DEPARTED (leaving from_venue), "
    "PROMOTED (new title at same venue), OTHER. "
    "mentor = the named chef they worked under (e.g. 'sous chef under X'), or null. "
    "evidence = the exact phrase from the article supporting the edge. "
    "confidence = high if the article states it outright, medium if implied, low if speculative. "
    "Do not extract guest appearances, pop-ups, suppliers, or recipe sentences as career moves. "
    "action OTHER is only for a stated career fact that is not a join, departure, or promotion. "
    "If the article states no lineage, return an empty edges array."
)

FIELDS = "person, from_venue, to_venue, role, action, mentor, date, evidence, confidence"

def build_edges_prompt(article_text):
    return (
        f"{article_text}\n\nExtract every chef-venue lineage edge stated in this article "
        f"as JSON with fields: {FIELDS}. "
        "evidence is the source citation: the exact supporting phrase from the article. Only edges explicitly stated; never infer."
    )

def _norm_quote(s):
    s = (s or "").lower().replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    return re.sub(r"\s+", " ", s).strip()

def evidence_in_article(evidence, article_text):
    """The quotation has to be a phrase the article actually contains."""
    ev = _norm_quote(evidence)
    if not ev:
        return False
    return ev in _norm_quote(article_text)

def parse_extraction(raw, article_text=None):
    """Validate model output.

    Drops edges with no person and venue, low confidence, empty evidence,
    guest/supplier roles, and promotions the quotation does not state.
    When article_text is given, evidence must appear in it.
    """
    # Imported lazily: the dossier module pulls in the elasticsearch client.
    from src.dossier import citation_supported
    out = []
    for e in raw.get("edges", []):
        if not e.get("person") or not (e.get("from_venue") or e.get("to_venue")):
            continue
        if e.get("confidence") == "low":
            continue
        evidence = (e.get("evidence") or "").strip()
        if not evidence:
            continue
        role = (e.get("role") or "").strip()
        action = e.get("action") or "OTHER"
        mentor = (e.get("mentor") or "").strip()
        if mentor.lower() in ("", "null", "none"):
            # "null" here is the model writing JSON null as a literal string
            # (or naming the concept), not a chef; it reached the ledger as a
            # mentor named "null" until graph_build learned to filter it
            mentor = None
        row = {
            "person": e["person"].strip(),
            "from_venue": (e.get("from_venue") or "").strip() or None,
            "to_venue": (e.get("to_venue") or "").strip() or None,
            "role": role,
            "action": action,
            "mentor": mentor,
            "date": e.get("date"),
            "evidence": evidence,
            "confidence": e.get("confidence"),
        }
        if not citation_supported(row):
            continue
        if article_text is not None and not evidence_in_article(evidence, article_text):
            continue
        out.append(row)
    return out

def _content_text(content):
    """Message content as plain text.

    Newer mistralai SDKs return `content` as a list of content parts even
    for JSON response_format; older ones return a str. Accept both."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict):
                parts.append(p.get("text") or "")
            else:
                parts.append(getattr(p, "text", "") or "")
        return "".join(parts)
    return str(content or "")


def call_mistral(client, article_text, model="mistral-large-latest"):
    """One extraction call; returns (content_text, usage). Kept separate
    from parsing so a paid call is always accounted for, even when its
    reply turns out unparseable."""
    resp = client.chat.complete(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": build_edges_prompt(article_text)},
        ],
        response_format={"type": "json_schema", "json_schema": {"name": "edges", "schema": SCHEMA, "strict": True}},
    )
    usage = getattr(resp, "usage", None)
    return _content_text(resp.choices[0].message.content), {
        "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
        "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
    }


def extract_edges(client, article_text, model="mistral-large-latest", with_usage=False):
    """Call Mistral chat with structured output; returns validated edge list.

    with_usage=True also returns the API's usage counts (prompt/completion
    tokens) so a paid run can enforce a spend cap from actuals."""
    content, usage = call_mistral(client, article_text, model=model)
    edges = parse_extraction(json.loads(content), article_text=article_text)
    if not with_usage:
        return edges
    return edges, usage
