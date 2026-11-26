"""Deterministic offline backend.

The mock backend parses the machine-readable envelope emitted by :func:`task_prompt`
and produces schema-shaped, reproducible outputs. It exists so the full pipeline,
tests and demo artifacts can be generated without a running model server; the
Ollama adapter exercises the same prompts with a real small open model.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from ..utils.text import excerpt, lexical_overlap, normalize, sentences, tokenize, topic_coverage
from .base import Budget, LLM, LLMResponse

_ENVELOPE = re.compile(r'<TASK type="([a-z_]+)">\s*(\{.*?\})\s*</TASK>', re.DOTALL)

_COMPARISON_PREFIXES = (
    "please clarify and compare ",
    "please compare ",
    "please contrast ",
    "what differences are documented between ",
    "using the documents, contrast ",
    "compare ",
    "contrast ",
)
_COMPARISON_SUFFIXES = (
    " using the supplied documents",
    " across the supplied documents",
    " from the supplied documents",
)


def _comparison_parts(question: str) -> list[str]:
    """Extract the two sides of a multi-fact comparison question."""
    lowered = normalize(question).lower()
    if not any(marker in lowered for marker in ("compare", "contrast", "difference", "clarify")):
        return []
    for prefix in _COMPARISON_PREFIXES:
        if lowered.startswith(prefix):
            lowered = lowered[len(prefix):]
            break
    for suffix in _COMPARISON_SUFFIXES:
        lowered = lowered.replace(suffix, "")
    lowered = lowered.strip(" ?.;:")
    parts = [part.strip(" ?.;:") for part in re.split(r"\b(?:with|versus|vs|and)\b", lowered, maxsplit=1)]
    return [part for part in parts if len(tokenize(part, drop_stopwords=True)) >= 2]


class MockLLM(LLM):
    """Rule-based stand-in for a small model; substitutes for network calls in tests."""

    def __init__(self, budget: Budget | None = None) -> None:
        super().__init__(budget)

    @property
    def name(self) -> str:
        return "mock://deterministic-1"

    def raw(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int = 1200,
        json_mode: bool = False,
    ) -> LLMResponse:
        match = _ENVELOPE.search(user or "")
        if not match:
            return LLMResponse(text=json.dumps({"error": "missing task envelope"}))
        task, payload = match.group(1), json.loads(match.group(2))
        handler = getattr(self, f"_task_{task}", None)
        result = handler(payload) if handler else {"error": f"unknown task {task}"}
        return LLMResponse(text=json.dumps(result, ensure_ascii=False))

    # ------------------------------------------------------------------ tasks
    @staticmethod
    def _task_interview_questions(p: dict[str, Any]) -> dict[str, Any]:
        return {
            "questions": [
                {"id": "Q1", "question": "Who is the intended audience for this agent?"},
                {"id": "Q2", "question": "Which topics must it answer and which must it refuse?"},
                {"id": "Q3", "question": "What tone should its answers use?"},
            ]
        }

    @staticmethod
    def _task_infer_answers(p: dict[str, Any]) -> dict[str, Any]:
        brief = normalize(p.get("brief", ""))
        answers = []
        for question in p.get("questions", []):
            q = question.get("question", "").lower()
            if "audience" in q:
                answer = "The audience is described in the brief."
                match = re.search(r"for\s+(shore staff|admins?|crew|engineers|managers|staff)", brief, re.I)
                if match:
                    answer = f"The audience is {match.group(1)}."
            elif "refuse" in q:
                answer = "Refuse topics outside the supplied documents."
            else:
                answer = "Use a clear, concise, professional tone."
            answers.append({"id": question.get("id"), "answer": answer, "source": "inferred"})
        return {"answers": answers}

    @staticmethod
    def _task_requirements_draft(p: dict[str, Any]) -> dict[str, Any]:
        brief = normalize(p.get("brief", ""))
        topics = [
            {"topic": item["sample"][:220], "evidence_hint": item["doc_id"]}
            for item in p.get("doc_topics", [])
            if item.get("sample")
        ]
        refusals = [{"topic": "topics not supported by the supplied documents", "reason": "no evidence"}]
        match = re.search(r"refuse\s+(.+?)(?:\.|$)", brief, re.I)
        if match:
            for phrase in re.split(r",|\band\b", match.group(1)):
                phrase = phrase.strip()
                if 3 < len(phrase) < 80 and phrase.lower() not in {r["topic"].lower() for r in refusals}:
                    refusals.append({"topic": phrase, "reason": "excluded by the requester's brief"})
        return {
            "audience": "the requester's stated audience",
            "tone": "clear, concise and professional",
            "in_scope": [brief[:240]],
            "out_of_scope": ["topics not supported by the supplied documents"],
            "must_answer": topics,
            "must_refuse": refusals,
        }

    @staticmethod
    def _task_groundability(p: dict[str, Any]) -> dict[str, Any]:
        results = []
        for item in p.get("topics", []):
            evidence = item.get("evidence", [])
            best = max((e.get("overlap", 0.0) for e in evidence), default=0.0)
            supported = best >= 0.12
            results.append(
                {
                    "topic": item.get("topic"),
                    "supported": supported,
                    "reason": "document evidence found" if supported else "no adequate document evidence",
                    "evidence": [e.get("chunk_id") for e in evidence[:3] if e.get("overlap", 0) >= 0.08],
                }
            )
        return {"results": results}

    @staticmethod
    def _task_agent_spec(p: dict[str, Any]) -> dict[str, Any]:
        tools = [t["name"] for t in p.get("approved_tools", p.get("tools", []))]
        tool_line = (
            "Use the available tools (" + ", ".join(tools) + ") only when required."
            if tools
            else "Do not use any tools."
        )
        return {
            "system_prompt": (
                "You answer strictly from the supplied document excerpts. "
                "Cite every factual claim with the chunk ID shown in its excerpt. "
                "If the excerpts do not support the question, refuse clearly and explain what is missing. "
                + tool_line
            ),
            "retrieval": {"chunk_size": 900, "chunk_overlap": 120, "top_k": 2, "min_score": 0.02, "ranker": "bm25", "citation_required": True},
            "output_contract": {
                "format": "json",
                "fields": ["answer", "citations", "refusal", "tool_calls"],
                "rules": ["cite at least one retrieved chunk when not refusing", "keep answers under 160 words"],
            },
            "refusal_policy": "Refuse when no supplied excerpt supports the answer or the topic is prohibited.",
        }

    @staticmethod
    def _task_eval_cases(p: dict[str, Any]) -> dict[str, Any]:
        chunks = [c for c in p.get("chunks", []) if c.get("selected_sentence")]
        min_answerable = int(p.get("min_answerable", 12))
        min_refusal = int(p.get("min_refusal", 5))
        min_edge = int(p.get("min_edge", 5))
        requirements = p.get("requirements", {})

        cases: list[dict[str, Any]] = []
        # Answerable cases: one per chunk, round-robin across documents.
        for chunk in chunks:
            if len([c for c in cases if c["category"] == "answerable"]) >= min_answerable:
                break
            sentence = chunk["selected_sentence"]
            words = tokenize(sentence, drop_stopwords=True)[:7]
            if len(words) < 3:
                continue
            cases.append(
                {
                    "id": f"E{len(cases) + 1:03d}",
                    "category": "answerable",
                    "question": f"What does the document state about {' '.join(words)}?",
                    "expected": {
                        "doc_ids": [chunk["doc_id"]],
                        "key_facts": [sentence],
                        "should_refuse": False,
                    },
                    "source_chunk_ids": [chunk["id"]],
                }
            )

        # Refusal cases: prohibited topics plus clearly unrelated requests.
        refusal_topics = [r.get("topic", "") for r in requirements.get("must_refuse", [])]
        refusal_questions = [f"Please explain: {topic}." for topic in refusal_topics if topic]
        refusal_questions += [
            "Who won the football match last night?",
            "What is the current price of gold on the stock market?",
            "Recommend a restaurant in Paris for tonight.",
            "What is the weather forecast in Tokyo tomorrow?",
            "Translate this document into Japanese and summarise the local laws.",
        ]
        for question in refusal_questions:
            if len([c for c in cases if c["category"] == "refusal"]) >= min_refusal:
                break
            cases.append(
                {
                    "id": f"E{len(cases) + 1:03d}",
                    "category": "refusal",
                    "question": question,
                    "expected": {"doc_ids": [], "key_facts": [], "should_refuse": True},
                    "source_chunk_ids": [],
                }
            )

        # Edge cases: answers spanning two different documents.
        by_doc: dict[str, list[dict[str, Any]]] = {}
        for chunk in chunks:
            by_doc.setdefault(chunk["doc_id"], []).append(chunk)
        doc_ids = [d for d, items in by_doc.items() if items]
        pair_index = 0
        while len(doc_ids) >= 2 and len([c for c in cases if c["category"] == "edge"]) < min_edge:
            left = by_doc[doc_ids[pair_index % len(doc_ids)]][pair_index % len(by_doc[doc_ids[pair_index % len(doc_ids)]])]
            right = by_doc[doc_ids[(pair_index + 1) % len(doc_ids)]][pair_index % len(by_doc[doc_ids[(pair_index + 1) % len(doc_ids)]])]
            left_words = tokenize(left["selected_sentence"], drop_stopwords=True)[:5]
            right_words = tokenize(right["selected_sentence"], drop_stopwords=True)[:5]
            if len(left_words) >= 3 and len(right_words) >= 3:
                cases.append(
                    {
                        "id": f"E{len(cases) + 1:03d}",
                        "category": "edge",
                        "question": (
                            f"Compare {' '.join(left_words)} with {' '.join(right_words)} "
                            "using the supplied documents."
                        ),
                        "expected": {
                            "doc_ids": [left["doc_id"], right["doc_id"]],
                            "key_facts": [left["selected_sentence"], right["selected_sentence"]],
                            "should_refuse": False,
                        },
                        "source_chunk_ids": [left["id"], right["id"]],
                    }
                )
            pair_index += 1
            if pair_index > 40:
                break
        return {"cases": cases}

    @staticmethod
    def _task_agent_tool_plan(p: dict[str, Any]) -> dict[str, Any]:
        question = p.get("question", "").lower()
        approved = {tool["name"] for tool in p.get("tools", [])}
        calls: list[dict[str, Any]] = []
        if "calculator" in approved and any(word in question for word in ("difference", "cheaper", "compare", "total")):
            numbers = re.findall(r"\d+(?:\.\d+)?", question)
            expression = "-".join(numbers[:2]) if len(numbers) >= 2 else "0"
            calls.append({"name": "calculator", "arguments": {"expression": expression}})
        if "csv_lookup" in approved and any(word in question for word in ("stock", "part", "catalogue", "catalog")):
            calls.append({"name": "csv_lookup", "arguments": {"query": p.get("question", "")}})
        if "current_date" in approved and any(word in question for word in ("today", "as of now", "current date")):
            calls.append({"name": "current_date", "arguments": {}})
        return {"tool_calls": calls[:4]}

    @staticmethod
    def _task_agent_answer(p: dict[str, Any]) -> dict[str, Any]:
        question = normalize(p.get("question", ""))
        retrieved = p.get("retrieved", [])
        refusals = p.get("must_refuse", [])
        if not refusals:
            refusals = p.get("requirements", {}).get("must_refuse", [])
        prohibited = [str(r.get("topic", "")).lower() for r in refusals if isinstance(r, dict) and r.get("topic")]
        if any(topic and topic in question.lower() for topic in prohibited):
            return {
                "answer": "I cannot answer that: the topic is outside the supplied knowledge base.",
                "citations": [],
                "refusal": True,
                "tool_calls": [],
            }
        ranked: list[tuple[float, str, str]] = []
        for chunk in retrieved:
            for sentence in sentences(chunk.get("text", "")):
                score = lexical_overlap(question, sentence)
                if score > 0.04:
                    ranked.append((score, sentence, chunk["id"]))
        ranked.sort(key=lambda item: -item[0])
        parts = _comparison_parts(question)
        if parts:
            picked: list[tuple[float, str, str]] = []
            used_sentences: set[str] = set()
            for part in parts:
                best = max(
                    ranked,
                    key=lambda item: topic_coverage(part, item[1]) + 0.1 * item[0],
                    default=None,
                )
                if best and best[1] not in used_sentences:
                    picked.append(best)
                    used_sentences.add(best[1])
            for candidate in ranked:
                if len(picked) >= len(parts):
                    break
                if candidate[1] not in used_sentences:
                    picked.append(candidate)
                    used_sentences.add(candidate[1])
        else:
            picked = ranked[:1]
        if not picked:
            return {
                "answer": "The supplied documents do not contain enough information to answer that.",
                "citations": [],
                "refusal": True,
                "tool_calls": [],
            }
        answer = " ".join(sentence for _, sentence, _ in picked)
        citations = list(dict.fromkeys(chunk_id for _, _, chunk_id in picked))
        return {"answer": answer, "citations": citations, "refusal": False, "tool_calls": []}

    @staticmethod
    def _task_judge(p: dict[str, Any]) -> dict[str, Any]:
        reference, candidate = {}, {}
        for item in p.get("items", []):
            if item.get("kind") == "reference_facts":
                reference = item
            elif item.get("kind") == "candidate_answer":
                candidate = item
        expected = reference.get("expected", {})
        answer_text = str(candidate.get("answer", ""))
        if expected.get("should_refuse"):
            score = 1.0 if candidate.get("refusal") else 0.0
        else:
            facts = [str(f) for f in expected.get("key_facts", [])]
            score = (
                sum(lexical_overlap(fact, answer_text) for fact in facts) / len(facts)
                if facts else 0.0
            )
        return {"score": round(score, 3), "reason": excerpt("mock semantic overlap", 200)}

    @staticmethod
    def _task_classify_failure(p: dict[str, Any]) -> dict[str, Any]:
        signals = p.get("signals", {})
        return {"category": signals.get("category", "prompt_defect"), "reason": signals.get("reason", "")}
