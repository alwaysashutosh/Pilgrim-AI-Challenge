"""Claims compliance evaluator: fixed regex guards (3.2, 3.3) + hybrid semantic check (3.1)."""

from __future__ import annotations

import json
import os
import re
from typing import Optional

import httpx
from rapidfuzz import fuzz

from app.models import CheckFinding, OCRLine, ProductMaster

# Rule 3.2: Medical / therapeutic words (never allowed unless in approved_claims)
# Prefix guard `(?:^|[^a-z])` catches OCR-merged phrases like "·Cureshair" without matching substrings like "secure".
MEDICAL_PATTERNS: list[tuple[str, str]] = [
    (r"(?:^|[^a-z])cures?(?:[^a-z]|$|hair|skin|acne|fall)", "cure/cures"),
    (r"(?:^|[^a-z])treat(?:s|ment|ing)?\b", "treat/treatment"),
    (r"(?:^|[^a-z])heals?\b|(?:^|[^a-z])healing\b", "heal"),
    (r"(?:^|[^a-z])prevents?\b|(?:^|[^a-z])prevention\b", "prevent"),
    (r"(?:^|[^a-z])diseases?\b", "disease"),
    (r"(?:^|[^a-z])medicines?\b|(?:^|[^a-z])medicinal\b", "medicine"),
    (r"clinically\s*proven", "clinically proven"),
]

# Rule 3.3: Absolute / guarantee words (never allowed)
# Note: also catch OCR-merged phrases like "100%guaranteedresults" or "instantresults"
ABSOLUTE_PATTERNS: list[tuple[str, str]] = [
    (r"100\s*%", "100%"),
    (r"guaranteed?", "guaranteed"),
    (r"\bpermanent(?:ly)?\b|permanent", "permanent"),
    (r"instant\s*results?", "instant results"),
    (r"\bmiracles?\b|miracle", "miracle"),
]

# Offline semantic synonym pairs for Rule 3.1 paraphrase matching when no LLM key is set
_SYNONYM_GROUPS: list[set[str]] = [
    {"all", "every"},
    {"boosts", "enhances", "improves", "increases"},
    {"radiance", "glow", "luminosity", "brightness"},
    {"brightens", "illuminates", "radiant"},
    {"lightweight", "light", "weightless", "airy"},
    {"nonsticky", "nongreasy", "greasefree", "notsticky"},
    {"controls", "reduces", "balances", "regulates"},
    {"excess", "extra", "surplus"},
    {"oil", "sebum", "shine"},
    {"gentle", "mild", "soft", "soothing"},
    {"cleanser", "wash", "facewash"},
    {"hydrating", "hydration", "moisturizing", "moisturising", "moisture"},
    {"longlasting", "72hour", "prolonged", "extended"},
    {"strengthens", "fortifies", "stronger"},
    {"breakage", "hairfall", "fall"},
    {"daily", "everyday"},
    {"suitable", "ideal", "made", "safe", "works"},
    {"evenlooking", "evens", "even"},
    {"tone", "complexion"},
]


def _normalize_text(text: str) -> str:
    cleaned = text.lower().strip()
    cleaned = cleaned.lstrip("·•-*▪◦ ")
    cleaned = re.sub(r"[^a-z0-9%+\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _compact_alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9%+]", "", text.lower())


def _expand_synonyms(tokens: list[str]) -> set[str]:
    expanded = set(tokens)
    for tok in tokens:
        for grp in _SYNONYM_GROUPS:
            if tok in grp:
                expanded |= grp
    return expanded


def _split_merged_words(tokens: list[str], vocab: set[str]) -> list[str]:
    """Split OCR-concatenated words (e.g. 'worksforevery') using dynamic programming over known vocab."""
    result: list[str] = []
    # Sort longer words first for DP segmentation
    known = sorted(vocab, key=len, reverse=True)
    for tok in tokens:
        if tok in vocab or len(tok) <= 4:
            result.append(tok)
            continue
        n = len(tok)
        dp: list[list[str] | None] = [None] * (n + 1)
        dp[0] = []
        for i in range(n):
            if dp[i] is None:
                continue
            for w in known:
                if tok.startswith(w, i):
                    cand = dp[i] + [w]
                    if dp[i + len(w)] is None or len(cand) < len(dp[i + len(w)]):  # type: ignore[arg-type]
                        dp[i + len(w)] = cand
        if dp[n] is not None:
            result.extend(dp[n])
        else:
            result.append(tok)
    return result


def _singularize(tok: str) -> str:
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _offline_semantic_match(candidate: str, approved_claims: list[str]) -> Optional[str]:
    """Deterministic fallback semantic equivalence matcher when LLM API is unavailable."""
    cand_norm = _normalize_text(candidate)
    cand_compact = _compact_alnum(candidate)

    vocab: set[str] = {"for", "the", "and", "with", "of", "to", "in", "on", "due", "skin", "type", "types", "hair", "pores", "look", "oil", "soft", "leaves", "free", "soap", "fragrance", "matte", "finish", "white", "cast", "broad", "spectrum", "dull", "use", "scalp", "nourishes", "tested", "dermatologically", "formula", "gel", "cream"}
    for grp in _SYNONYM_GROUPS:
        vocab |= grp
    for c in approved_claims:
        vocab.update(w for w in _normalize_text(c).split() if len(w) > 1)

    for claim in approved_claims:
        app_norm = _normalize_text(claim)
        app_compact = _compact_alnum(claim)
        # Exact or OCR-space-collapsed match
        if cand_compact == app_compact or fuzz.ratio(cand_compact, app_compact) >= 88:
            return claim
        # Token-level synonym expansion overlap (with OCR merged-word splitting)
        raw_cand_tokens = [t for t in cand_norm.split() if len(t) > 1]
        cand_tokens = [_singularize(t) for t in _split_merged_words(raw_cand_tokens, vocab)]
        app_tokens = [_singularize(t) for t in app_norm.split() if len(t) > 1]
        if not cand_tokens or not app_tokens:
            continue
        cand_exp = _expand_synonyms(cand_tokens) | {_singularize(w) for w in _expand_synonyms(cand_tokens)}
        app_exp = _expand_synonyms(app_tokens) | {_singularize(w) for w in _expand_synonyms(app_tokens)}
        stops = {"for", "the", "and", "with", "of", "to", "in", "on", "due"}
        c_core = {t for t in cand_tokens if t not in stops}
        a_core = {t for t in app_tokens if t not in stops}
        if not c_core or not a_core:
            continue
        c_hit = sum(1 for t in c_core if t in app_exp) / len(c_core)
        a_hit = sum(1 for t in a_core if t in cand_exp) / len(a_core)
        if c_hit >= 0.75 and a_hit >= 0.65:
            return claim
    return None


def _llm_semantic_match(candidate: str, approved_claims: list[str]) -> Optional[bool]:
    """Optional LLM semantic equivalence check for Rule 3.1 when API key is configured.

    Returns True (equivalent), False (unapproved), or None (LLM unavailable/failed).
    """
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not openai_key and not gemini_key:
        return None

    prompt = (
        "You are a cosmetic regulatory compliance checker.\n"
        f"Approved claims: {json.dumps(approved_claims)}\n"
        f"Pack claim: {json.dumps(candidate)}\n"
        "Does the pack claim say essentially the same thing as at least one approved claim "
        "(without adding stronger, medical, or unsupported promises)?\n"
        'Respond strictly in JSON: {"equivalent": true} or {"equivalent": false}.'
    )

    try:
        if openai_key:
            resp = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_object"},
                    "temperature": 0,
                },
                timeout=12.0,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return bool(json.loads(content).get("equivalent", False))

        if gemini_key:
            model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
            resp = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                },
                timeout=12.0,
            )
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
            return bool(json.loads(text).get("equivalent", False))
    except Exception:
        return None
    return None


def extract_candidate_claims(lines: list[OCRLine], product: ProductMaster) -> list[OCRLine]:
    """Identify claim bullet/marketing lines on the FRONT (or SINGLE) panel."""
    front_lines = [ln for ln in lines if ln.panel in ("FRONT", "SINGLE")]
    candidates: list[OCRLine] = []

    prod_compact = _compact_alnum(product.product_name)
    var_compact = _compact_alnum(product.variant)

    for ln in front_lines:
        txt = ln.text.strip()
        if not txt:
            continue
        # Skip panel tag ("A01 - FRONT"), brand ("PILGRIM"), net quantity ("30 ml"), and title/variant
        if re.match(r"^A\d+(?:_v\d+)?\s*-\s*(FRONT|BACK)$", txt, re.IGNORECASE):
            continue
        if _compact_alnum(txt) in {"pilgrim"}:
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?\s*(?:ml|l|g|kg)", txt.replace(" ", ""), re.IGNORECASE):
            continue
        if ln.ink_height_px >= 26.0:  # Large display product title lines
            continue
        c_txt = _compact_alnum(txt)
        if c_txt in prod_compact or prod_compact in c_txt or fuzz.ratio(c_txt, prod_compact) >= 82:
            continue
        if var_compact and (c_txt == var_compact or fuzz.ratio(c_txt, var_compact) >= 85):
            continue
        # Skip standalone "50" wrapped from "Matte Sunscreen SPF 50"
        if re.fullmatch(r"\d+", txt):
            continue
        # Bullet lines or descriptive marketing claims
        candidates.append(ln)
    return candidates


def evaluate_claims(
    artwork_id: str, lines: list[OCRLine], product: ProductMaster
) -> tuple[list[CheckFinding], str]:
    """Run Rules 3.1, 3.2, and 3.3 on extracted claims and full pack text."""
    findings: list[CheckFinding] = []
    approved_joined = " | ".join(product.approved_claims).lower()
    ai_mode = "LLM+Deterministic" if (os.getenv("OPENAI_API_KEY") or os.getenv("GEMINI_API_KEY")) else "OfflineSemantic+Deterministic"

    # Scan candidate claim lines
    claim_lines = extract_candidate_claims(lines, product)
    flagged_texts: set[str] = set()

    for ln in claim_lines:
        txt = ln.text.strip()
        low = txt.lower()
        compact = _compact_alnum(txt)

        # Rule 3.2: Medical / therapeutic words
        med_hits: list[str] = []
        for pat, label in MEDICAL_PATTERNS:
            if re.search(pat, low) and label.split("/")[0] not in approved_joined:
                med_hits.append(label)
        if med_hits:
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="FORBIDDEN_MEDICAL_CLAIM",
                    rule_id="3.2",
                    panel=ln.panel,
                    bbox=ln.bbox,
                    source="RULE",
                    detail=f"[Rule 3.2] {ln.panel} panel contains forbidden medical/therapeutic claim word(s) ({', '.join(med_hits)}) in: '{txt}'",
                )
            )
            flagged_texts.add(txt)

        # Rule 3.3: Absolute / guarantee words
        abs_hits: list[str] = []
        for pat, label in ABSOLUTE_PATTERNS:
            if re.search(pat, low) or re.search(pat, compact):
                abs_hits.append(label)
        if abs_hits:
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="FORBIDDEN_ABSOLUTE_CLAIM",
                    rule_id="3.3",
                    panel=ln.panel,
                    bbox=ln.bbox,
                    source="RULE",
                    detail=f"[Rule 3.3] {ln.panel} panel contains forbidden absolute/guarantee word(s) ({', '.join(abs_hits)}) in: '{txt}'",
                )
            )
            flagged_texts.add(txt)

        # Rule 3.1: Unapproved claim check (only if not already caught by 3.2/3.3, or also check approval)
        matched_approved = _offline_semantic_match(txt, product.approved_claims)
        if matched_approved is not None:
            continue

        llm_equiv = _llm_semantic_match(txt, product.approved_claims)
        if llm_equiv is True:
            continue

        # Only emit UNAPPROVED_CLAIM if not already reported under 3.2/3.3?
        # Wait: brief/rules say "100% guaranteed results" & "Cures hair fall in 2 weeks" violate 3.2/3.3 AND are unapproved (3.1).
        # Reporting the specific 3.2 / 3.3 violation avoids duplicate double-counting on the same bullet unless neither 3.2 nor 3.3 matched!
        if txt not in flagged_texts:
            findings.append(
                CheckFinding(
                    artwork=artwork_id,
                    error_type="UNAPPROVED_CLAIM",
                    rule_id="3.1",
                    panel=ln.panel,
                    bbox=ln.bbox,
                    source="AI",
                    detail=f"[Rule 3.1] {ln.panel} panel claim '{txt}' is not in approved claims for {product.product_name}: {product.approved_claims}",
                )
            )

    return findings, ai_mode
