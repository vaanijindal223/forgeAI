"""Deterministic normalization of intake answers into structured requirements.

The LLM draft remains useful for phrasing, but requester answers are
authoritative.  This module projects those answers into the fields the rest of
the factory consumes and records a traceable consumption report.
"""

from __future__ import annotations

import re
from typing import Any

from ..utils.text import excerpt, lexical_overlap, normalize, sentences, tokenize

_TONE_WORDS = (
    "professional",
    "formal",
    "informal",
    "casual",
    "clear",
    "concise",
    "authoritative",
    "friendly",
    "employee-friendly",
    "empathetic",
    "neutral",
    "simple",
    "easy to understand",
)

_BRIEF_INTERROGATIVE = re.compile(
    r"^(?:how many|how much|what|which|when|where|why|who|is|are|do|does|did|can|could|should|would|will)\b",
    re.IGNORECASE,
)
_TOPIC_MARKERS = (
    re.compile(r"(?:should|must|will)?\s*cover(?:ing)?\s+", re.IGNORECASE),
    re.compile(r"(?:should|must)\s+answer\s+questions\s+(?:about|on)\s+", re.IGNORECASE),
    re.compile(r"(?:should|must)\s+help\s+[\w\s'-]{0,40}?\s+understand\s+", re.IGNORECASE),
    re.compile(r"(?:topics?|areas?)\s+(?:such as|including)?\s*", re.IGNORECASE),
    re.compile(r"(?:must|should)\s+answer\s+", re.IGNORECASE),
)
_REFUSAL_CUES = (
    "must not",
    "should not",
    "do not provide",
    "must refuse",
    "should refuse",
    "refuse to",
    "unsupported answers",
    "outside the policy",
    "outside the scope",
    "prohibited",
    "cannot answer",
    "not documented",
)
_ORG_STOPWORDS = {"the", "this", "full-time", "contractors", "people", "employees", "india"}
_META_TOPIC_MARKERS = (
    "i need",
    "assistant",
    "agent that",
    "answers questions",
    "answer questions",
    "answers employee questions",
    "help employees understand",
    "using only",
)
_METADATA_TOPIC_MARKERS = (
    "page 1",
    "version ",
    "effective ",
    "document owner",
    "review cycle",
    "applies to",
    "last reviewed",
    "sample internal policy document",
    "sample document",
    "fictional sample",
    "policy version",
)
_BUILD_FRAGMENT_RE = re.compile(
    r"^(?:i\s+need|build|create|design|develop|generate|make)\b", re.IGNORECASE
)
_RESPONSE_STYLE_MARKERS = (
    "answer exclusively",
    "multi-part",
    "cite supporting",
    "citations to",
    "factual claims",
    "structured bullets",
    "simple language",
    "answer questions completely",
    "answers questions completely",
    "never promise",
    "do not invent",
)
_RESPONSE_STYLE_EXACT = {
    "exclusively",
    "tone",
    "professional",
    "customer-friendly",
    "employee-friendly",
    "reassuring",
    "concise",
    "clear",
    "helpful",
}
_RESPONSE_STYLE_CONTEXT_RE = re.compile(
    r"\b(?:assistant|agent)\b.*\b(?:professional|customer-friendly|employee-friendly|reassuring|concise|clear|helpful)\b"
    r"|\b(?:should|must)\s+be\b.*\b(?:professional|customer-friendly|employee-friendly|reassuring|concise|clear|helpful)\b",
    re.IGNORECASE,
)


def _requester_answers(clarifications: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "id": str(item.get("id", "")),
            "question": normalize(str(item.get("question", ""))),
            "answer": normalize(str(item.get("answer", ""))),
        }
        for item in clarifications
        if isinstance(item, dict) and str(item.get("source", "")) == "requester" and str(item.get("answer", "")).strip()
    ]


def _combined_text(clarifications: list[dict[str, Any]], brief: str = "") -> str:
    parts = [brief] + [item["answer"] for item in _requester_answers(clarifications)]
    return normalize(" ".join(part for part in parts if part))


def _first_sentence_containing(text: str, cues: tuple[str, ...]) -> str:
    for sentence in sentences(text):
        lowered = sentence.lower()
        if any(cue in lowered for cue in cues):
            return normalize(sentence)
    return ""


def _clause_after(text: str, regex: re.Pattern[str]) -> str:
    match = regex.search(text)
    if not match:
        return ""
    remainder = text[match.end() :]
    return normalize(re.split(r"(?<=[.!?])\s+|\n", remainder, maxsplit=1)[0])


def _split_list(text: str) -> list[str]:
    parts = re.split(r";|,|\s+or\s+|\s+and\s+", text)
    return [normalize(part) for part in parts if normalize(part)]


def _singularize(phrase: str) -> str:
    value = normalize(phrase).lower()
    replacements = {
        "notice periods": "notice period",
        "learning benefits": "learning allowance",
        "learning allowances": "learning allowance",
        "statutory eligibility conditions": "statutory eligibility conditions",
    }
    return replacements.get(value, value)


def _clean_topic(phrase: str) -> str:
    value = normalize(phrase).strip(" .;:-")
    value = re.sub(
        r"^(?:their|the|a|an|about|including|include|cover|covering|should|must|"
        r"to\s+answer\s+(?:questions\s+)?about|answer\s+(?:questions\s+)?about|"
        r"questions\s+about|information\s+about|help\s+employees\s+understand)\s+",
        "",
        value,
        flags=re.IGNORECASE,
    )
    value = re.sub(r"\s+", " ", value).strip(" .;:-")
    value = re.sub(
        r"\b(?:using only|using the|in the supplied documents|from the documents|using the documents)\b.*$",
        "",
        value,
        flags=re.IGNORECASE,
    ).strip(" .;:-")
    return _singularize(value)


def _is_meta_topic(topic: str) -> bool:
    """Reject agent-purpose phrases that are not document facts to cover."""
    lowered = normalize(topic).lower()
    return bool(lowered) and any(marker in lowered for marker in _META_TOPIC_MARKERS)


def _is_metadata_topic(topic: str) -> bool:
    """Reject document headers and metadata blocks masquerading as coverage topics."""
    lowered = normalize(topic).lower()
    return sum(1 for marker in _METADATA_TOPIC_MARKERS if marker in lowered) >= 3


def _is_agent_build_fragment(topic: str) -> bool:
    """Reject 'build/create an assistant' fragments split out of a brief purpose."""
    return bool(_BUILD_FRAGMENT_RE.match(normalize(topic)))


def _is_response_style_topic(topic: str) -> bool:
    """Reject response-policy instructions that are not document facts to answer."""
    lowered = normalize(topic).lower()
    return (
        lowered in _RESPONSE_STYLE_EXACT
        or any(marker in lowered for marker in _RESPONSE_STYLE_MARKERS)
        or bool(_RESPONSE_STYLE_CONTEXT_RE.search(lowered))
    )


def brief_topic(brief: str) -> str:
    """Extract the concrete ask from a brief, including interrogative briefs."""
    value = normalize(brief).strip()
    if not value:
        return ""
    if "about" in value.lower() or "covering" in value.lower():
        value = _clause_after(value, re.compile(r"\b(?:about|cover(?:ing)?)\s+", re.IGNORECASE))
    value = value.strip(" ?.!:")
    value = _BRIEF_INTERROGATIVE.sub("", value).strip(" ?.!:")
    value = re.sub(
        r"\b(?:are|is)\s+(?:employees|the policy|it)\s+(?:entitled\s+to|covered|specified|documented)\b.*$",
        "",
        value,
        flags=re.IGNORECASE,
    ).strip(" ?.!:")
    value = re.sub(
        r"\b(?:using only|using the|in the supplied documents|from the documents|"
        r"using the documents|must refuse|should refuse|it must|must not|should not)\b.*$",
        "",
        value,
        flags=re.IGNORECASE,
    ).strip(" ?.!:")
    return normalize(value)[:300]


def brief_topic_parts(brief: str) -> list[str]:
    """Return the individual asks inside a brief's core topic phrase."""
    return [
        part
        for part in _split_list(brief_topic(brief))
        if (
            len(part) >= 3
            and not _is_meta_topic(part)
            and not _is_metadata_topic(part)
            and not _is_agent_build_fragment(part)
            and not _is_response_style_topic(part)
        )
    ]


def _audience_from_text(text: str) -> str:
    match = re.search(r"audience\s*(?:is|:)?\s*([^.]+)", text, re.IGNORECASE)
    if match:
        return normalize(match.group(1)).strip(" .;:")
    for pattern in (r"\b(?:intended audience is)\s+([^.;]{3,120})", r"\b(?:applies to|for)\s+([^.;]{3,120})"):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            candidate = normalize(match.group(1)).strip(" .;:")
            if any(word in candidate.lower() for word in ("employee", "staff", "user", "customer", "engineer", "manager")):
                return candidate
    for pattern in (r"^([A-Z][^.]{3,120}?)\.\s", r"^([A-Z][^.;]{3,120}?)(?:\.|$)"):
        match = re.search(pattern, text)
        if match and any(
            word in match.group(1).lower()
            for word in ("employee", "staff", "user", "customer", "engineer", "manager")
        ):
            return normalize(match.group(1)).strip(" .;:")
    return ""


def extract_audience(clarifications: list[dict[str, Any]], brief: str = "") -> str:
    for item in _requester_answers(clarifications):
        audience = _audience_from_text(item["answer"])
        if audience:
            return audience
    return _audience_from_text(brief)


def _tone_from_text(text: str) -> list[str]:
    lowered = text.lower()
    if not any(cue in lowered for cue in ("tone", "professional", "formal", "casual", "concise", "clear", "friendly")):
        return []
    return list(dict.fromkeys(word for word in _TONE_WORDS if word in lowered))


def extract_tone(clarifications: list[dict[str, Any]], brief: str = "") -> str:
    found: list[str] = []
    for item in _requester_answers(clarifications):
        for word in _tone_from_text(item["answer"]):
            if word not in found:
                found.append(word)
    for word in _tone_from_text(brief):
        if word not in found:
            found.append(word)
    return ", ".join(found)


def _topics_from_text(text: str) -> list[str]:
    lowered = text.lower()
    parts = re.split(r"(?<=[.!?])\s+", text) if any(
        word in lowered for word in ("must not", "should not", "refuse", "outside the policy", "must refuse")
    ) else [text]
    topics: list[str] = []
    for part in parts:
        for marker in _TOPIC_MARKERS:
            clause = _clause_after(part, marker)
            if not clause:
                continue
            for phrase in _split_list(clause):
                topic = _clean_topic(phrase)
                if (
                    len(topic) >= 3
                    and not any(bad in topic for bad in ("not ", "must ", "should ", "refuse", "unsupported", "outside", "using only"))
                    and not _is_meta_topic(topic)
                    and not _is_metadata_topic(topic)
                    and not _is_agent_build_fragment(topic)
                    and not _is_response_style_topic(topic)
                    and all(topic.lower() != existing.lower() for existing in topics)
                ):
                    topics.append(topic)
    return topics


def extract_topics(
    clarifications: list[dict[str, Any]], brief: str, include_brief: bool = True
) -> list[str]:
    topics: list[str] = []
    for item in _requester_answers(clarifications):
        for topic in _topics_from_text(item["answer"]):
            if all(topic.lower() != existing.lower() for existing in topics):
                topics.append(topic)
    if include_brief:
        for topic in _topics_from_text(brief):
            if all(topic.lower() != existing.lower() for existing in topics):
                topics.append(topic)
        for part in brief_topic_parts(brief):
            if all(part.lower() != existing.lower() for existing in topics):
                topics.insert(0, part)
    leave_specific = [topic for topic in topics if any(kind in topic for kind in ("sick leave", "casual leave", "parental leave", "annual leave", "annual paid leave"))]
    if leave_specific:
        topics = [topic for topic in topics if topic != "leave entitlements"]
    return topics


def extract_refusals(clarifications: list[dict[str, Any]]) -> list[tuple[str, str]]:
    refusals: list[tuple[str, str]] = []
    for item in _requester_answers(clarifications):
        for sentence in sentences(item["answer"]):
            lowered = sentence.lower()
            if not any(cue in lowered for cue in _REFUSAL_CUES):
                continue
            if "unsupported answers about" in lowered:
                clause = _clause_after(sentence, re.compile(r"unsupported answers about\s+", re.IGNORECASE))
            elif "outside the policy" in lowered or "outside the scope" in lowered:
                clause = re.split(r"\s+(?:are|is)\s+outside\b", sentence, flags=re.IGNORECASE)[0]
                clause = re.split(r"\bunless\b", clause, flags=re.IGNORECASE)[0]
            elif "must refuse" in lowered or "should refuse" in lowered or "refuse to" in lowered:
                clause = _clause_after(
                    sentence,
                    re.compile(
                        r"(?:must|should\s+)?refuse\s+to\s+"
                        r"(?:speculate\s+(?:about|on)|answer\s+(?:questions\s+)?(?:about|on)|"
                        r"discuss|cover|answer|topics?\s+(?:about|on))?"
                        r"(?:\s+about|\s+on|:)?\s*",
                        re.IGNORECASE,
                    ),
                )
            elif "do not provide" in lowered:
                clause = _clause_after(sentence, re.compile(r"do not provide\s+", re.IGNORECASE))
            else:
                clause = _clause_after(sentence, re.compile(r"(?:must|should)\s+not\s+[^.]{0,80}?\s+about\s+", re.IGNORECASE))
            for phrase in _split_list(clause):
                topic = _clean_topic(phrase)
                if (
                    len(topic) >= 3
                    and not topic.startswith(("invent ", "provide ", "assume "))
                    and all(topic.lower() != existing.lower() for existing, _ in refusals)
                ):
                    refusals.append((topic, excerpt(sentence, 220)))
    return refusals


def extract_response_policy(clarifications: list[dict[str, Any]], brief: str = "") -> str:
    selected: list[str] = []
    cues = (
        "answer only",
        "using only",
        "answer questions using only",
        "cite",
        "evidence",
        "state when",
        "information is missing",
        "do not invent",
        "do not provide",
        "do not present",
        "distinguish documented facts",
        "documented",
    )
    for text in [brief] + [item["answer"] for item in _requester_answers(clarifications)]:
        for sentence in sentences(text):
            if any(cue in sentence.lower() for cue in cues):
                clean = normalize(sentence)
                if clean not in selected:
                    selected.append(clean)
    combined_text = _combined_text(clarifications, brief).lower()
    if "cite" not in combined_text and "evidence" not in combined_text:
        selected.append("Cite evidence for every factual claim.")
    if "assume" in combined_text or "documented facts" in combined_text:
        selected.append("Do not present assumptions as policy facts.")
    return " ".join(selected)


def extract_refusal_policy(clarifications: list[dict[str, Any]], brief: str = "") -> str:
    policy = _first_sentence_containing(
        _combined_text(clarifications, brief),
        ("information is missing", "ambiguous", "not specified", "unavailable", "refuse"),
    )
    return policy or "Refuse when the supplied documents do not state the requested information."


def extract_escalation(clarifications: list[dict[str, Any]], brief: str = "") -> str:
    text = _combined_text(clarifications, brief)
    match = re.search(
        r"direct(?:\s+the)?\s+(?:[Ee]mployees?|[Uu]sers?|[Rr]equesters?|[Pp]erson)?\s*to\s+"
        r"([A-Z][A-Za-z&]+(?:\s+[A-Z][A-Za-z&]+){0,3})",
        text,
    )
    return normalize(match.group(1)).strip(" .;:") if match else ""


def extract_organization(clarifications: list[dict[str, Any]], brief: str) -> str:
    text = _combined_text(clarifications, brief)
    for match in re.finditer(r"\b(?:at|for)\s+([A-Z][\w&.-]*(?:\s+[A-Z][\w&.-]*){0,3})", text):
        candidate = normalize(match.group(1)).strip(" .;:")
        if candidate.split()[0].lower() in _ORG_STOPWORDS or len(candidate) < 4:
            continue
        return candidate
    return ""


def infer_domain(clarifications: list[dict[str, Any]], brief: str) -> str:
    text = _combined_text(clarifications, brief).lower()
    if "hr" in text or ("employee" in text and "policy" in text):
        return "HR policy"
    if "supplier" in text or "procurement" in text or "spare" in text:
        return "procurement"
    if "catalogue" in text or "inventory" in text:
        return "catalogue"
    if "policy" in text:
        return "policy"
    return "document"


def classify_brief_intent(
    brief: str,
    clarifications: list[dict[str, Any]],
    topics: list[str],
    refusals: list[tuple[str, str]],
) -> dict[str, str]:
    text = _combined_text(clarifications, brief).lower()
    explicit_single = any(
        marker in text
        for marker in ("single-purpose", "single purpose", "single question", "only this question", "one question only", "just this question")
    )
    if explicit_single:
        return {
            "intent": "single_question",
            "rationale": "The requester explicitly limited the agent to one question.",
            "source": "clarifications",
        }
    domain_signals = any(
        marker in text
        for marker in ("assistant", "domain", "answers questions", "should cover", "help employees understand", "general document")
    )
    if len(topics) >= 3 or len(refusals) >= 3 or domain_signals:
        return {
            "intent": "domain_assistant",
            "rationale": "Interview answers specify a reusable topic set, refusal policy or audience.",
            "source": "clarifications",
        }
    if _BRIEF_INTERROGATIVE.match(brief.strip()) or "?" in brief:
        return {
            "intent": "single_question",
            "rationale": "The brief is a single question and the requester gave no broader domain scope.",
            "source": "brief",
        }
    return {
        "intent": "domain_assistant",
        "rationale": "The brief describes an agent rather than one isolated question.",
        "source": "brief",
    }


def build_purpose(
    brief: str,
    intent: dict[str, str],
    audience: str,
    domain: str,
    organization: str,
    topics: list[str],
) -> str:
    core = brief_topic(brief)
    if intent["intent"] == "single_question":
        return f"A single-purpose assistant that answers: {core or brief.strip()}."
    audience_descriptor = "employee-facing" if "employee" in audience.lower() else "user-facing"
    subject = "employee questions" if "employee" in audience.lower() else "questions"
    target = organization or "the supplied documents"
    article = "An" if audience_descriptor == "employee-facing" else "A"
    if organization:
        return (
            f"{article} {audience_descriptor} {domain} assistant for {target} that answers {subject} "
            f"using the uploaded official {domain} documents."
        )
    return (
        f"{article} {audience_descriptor} {domain} assistant that answers {subject} "
        f"using the uploaded official {domain} documents."
    )


def _source_ids_for(values: list[str], clarifications: list[dict[str, Any]]) -> list[str]:
    sources: list[str] = []
    lowered = [
        (str(item.get("id", "")), normalize(str(item.get("answer", ""))).lower())
        for item in clarifications
        if isinstance(item, dict) and str(item.get("source", "")) == "requester"
    ]
    for value in values:
        needle = normalize(str(value)).lower()
        if len(needle) < 4:
            continue
        for qid, answer in lowered:
            if needle in answer and qid not in sources:
                sources.append(qid)
    return sources


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        clean = normalize(value).strip(" .;:")
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            result.append(clean)
    return result


def project_requirements(
    draft: dict[str, Any],
    brief: str,
    clarifications: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return deterministic, validated requirement fields plus a consumption report."""
    draft = dict(draft or {})
    audience = extract_audience(clarifications, brief) or normalize(str(draft.get("audience", "")))
    tone = extract_tone(clarifications, brief) or normalize(str(draft.get("tone", ""))) or "clear and professional"
    draft_topics: list[str] = []
    for item in draft.get("must_answer", []) or []:
        if isinstance(item, dict):
            topic = normalize(str(item.get("topic", "")))
        else:
            topic = normalize(str(item))
        if (
            topic
            and not _is_meta_topic(topic)
            and not _is_metadata_topic(topic)
            and not _is_agent_build_fragment(topic)
            and not _is_response_style_topic(topic)
        ):
            draft_topics.append(topic)
    topics = extract_topics(clarifications, brief, include_brief=True)
    for topic in draft_topics:
        if all(topic.lower() != existing.lower() for existing in topics):
            topics.append(topic)
    # A short brief phrase such as "benefits" is satisfied by a longer,
    # document-derived draft topic; do not create a false groundability gap for it.
    core_parts = brief_topic_parts(brief)
    longer_drafts = [topic for topic in draft_topics if len(topic) > max(24, len(" ".join(core_parts)))]
    for part in core_parts:
        tokens = tokenize(part, drop_stopwords=True)
        if any(
            all(token in candidate.lower() for token in tokens) or lexical_overlap(part, candidate) >= 0.6
            for candidate in longer_drafts
        ):
            topics = [topic for topic in topics if topic.lower() != part.lower()]
    refusals = extract_refusals(clarifications)
    intent = classify_brief_intent(brief, clarifications, topics, refusals)
    domain = infer_domain(clarifications, brief)
    organization = extract_organization(clarifications, brief)
    purpose = build_purpose(brief, intent, audience, domain, organization, topics)
    core = brief_topic(brief)
    core_keys = {part.lower() for part in core_parts} | ({core.lower()} if core else set())

    draft_refusals = [
        (normalize(str(item.get("topic", ""))), normalize(str(item.get("reason", ""))))
        for item in draft.get("must_refuse", [])
        if isinstance(item, dict) and str(item.get("topic", "")).strip()
    ]
    for topic, reason in draft_refusals:
        if all(topic.lower() != existing.lower() for existing, _ in refusals):
            refusals.append((topic, reason or "excluded by the requester's brief"))

    contradiction_topics: list[str] = []
    refusal_keys = {topic.lower() for topic, _ in refusals}
    topics = [topic for topic in topics if topic.lower() not in refusal_keys or contradiction_topics.append(topic)]
    if intent["intent"] == "single_question":
        topics = [core] if core and core.lower() not in refusal_keys else list(topics)

    must_answer = [
        {"topic": topic, "evidence_hint": "brief" if topic.lower() in core_keys else "intake"}
        for topic in topics
    ]
    must_refuse = [{"topic": topic, "reason": reason} for topic, reason in refusals]

    ignored_out = {topic.lower() for topic, _ in refusals}
    out_of_scope = [
        str(item)
        for item in draft.get("out_of_scope", [])
        if normalize(str(item)).lower() not in ignored_out
    ]
    out_of_scope = _dedupe(out_of_scope + [topic for topic, _ in refusals])
    in_scope = [purpose]
    if intent["intent"] == "domain_assistant" and topics:
        in_scope.append("Documented topics: " + ", ".join(topics))
    else:
        in_scope.append(core or brief.strip())
    in_scope.extend(str(item) for item in draft.get("in_scope", []) if str(item).strip())
    in_scope = _dedupe(in_scope)

    response_policy = extract_response_policy(clarifications, brief)
    refusal_policy = extract_refusal_policy(clarifications, brief)
    escalation = extract_escalation(clarifications, brief)
    if escalation:
        response_policy = " ".join(
            _dedupe(
                [
                    response_policy,
                    f"Direct the requester to {escalation} when the policy does not cover the situation.",
                ]
            )
        )
        refusal_policy = " ".join(
            _dedupe(
                [
                    refusal_policy,
                    f"Direct the requester to {escalation} for confirmation.",
                ]
            )
        )
    evidence_requirements = _dedupe(
        [
            "Every factual claim must cite retrieved evidence from the uploaded documents.",
            "Unsupported facts must be explicitly identified instead of inferred.",
        ]
    )

    field_values: dict[str, list[str]] = {
        "purpose": [purpose, domain, organization],
        "intent": [intent["source"]],
        "audience": [audience],
        "scope": in_scope + out_of_scope,
        "tone": [tone] + [word for word in _TONE_WORDS if word in tone.lower()],
        "must_answer": [item["topic"] for item in must_answer],
        "must_refuse": [item["topic"] for item in must_refuse],
        "response_policy": response_policy.split(". ") if response_policy else [],
        "refusal_policy": refusal_policy.split(". ") if refusal_policy else [],
        "escalation": [escalation],
    }
    consumption: list[dict[str, Any]] = []
    for item in clarifications:
        if not isinstance(item, dict):
            continue
        qid = str(item.get("id", ""))
        question = normalize(str(item.get("question", "")))
        answer = normalize(str(item.get("answer", "")))
        if str(item.get("source", "")) != "requester" or not answer:
            consumption.append(
                {
                    "clarification_id": qid,
                    "question": question,
                    "answer": answer,
                    "consumed": False,
                    "fields": [],
                    "reason": "No requester answer was supplied; the brief was used instead.",
                }
            )
            continue
        fields = [
            field
            for field, values in field_values.items()
            if _source_ids_for(values, [item]) and qid
        ]
        consumption.append(
            {
                "clarification_id": qid,
                "question": question,
                "answer": answer,
                "consumed": bool(fields),
                "fields": fields,
                "reason": "" if fields else "No structured field matched; answer preserved verbatim and passed downstream.",
            }
        )

    requester_count = sum(1 for item in clarifications if isinstance(item, dict) and str(item.get("source", "")) == "requester")
    unconsumed = [entry for entry in consumption if str(entry.get("reason", "")).startswith("No structured field")]
    warnings: list[str] = []
    for entry in unconsumed:
        warnings.append(f"{entry['clarification_id']}: {entry['reason']}")
    for topic in contradiction_topics:
        warnings.append(f"Topic '{topic}' appeared in both must-answer and must-refuse; refusal takes precedence.")
    if intent["intent"] == "domain_assistant" and not must_answer:
        warnings.append("Domain assistant has no must-answer topics.")
    if refusals and not refusal_policy:
        warnings.append("Refusal topics exist but no refusal policy was extracted.")

    critical_missing: list[str] = []
    if requester_count and not audience:
        critical_missing.append("audience")
    if intent["intent"] == "domain_assistant" and not must_answer:
        critical_missing.append("must_answer")
    if refusals and not must_refuse:
        critical_missing.append("must_refuse")

    return {
        "purpose": purpose,
        "intent": intent,
        "audience": audience,
        "tone": tone,
        "scope": {"in_scope": in_scope, "out_of_scope": out_of_scope},
        "must_answer": must_answer,
        "must_refuse": must_refuse,
        "response_policy": response_policy,
        "refusal_policy": refusal_policy,
        "escalation": escalation,
        "evidence_requirements": evidence_requirements,
        "intake_consumption": consumption,
        "intake_validation": {
            "consumed_answers": sum(1 for entry in consumption if entry["consumed"]),
            "submitted_answers": requester_count,
            "unconsumed_answers": [entry["clarification_id"] for entry in unconsumed],
            "warnings": _dedupe(warnings),
            "critical_missing": critical_missing,
            "blocking": bool(critical_missing),
        },
        "requirements_version": 2,
    }
