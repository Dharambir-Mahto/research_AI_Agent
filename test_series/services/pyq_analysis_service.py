"""
PYQ Pattern Analysis Service for UPSC Civil Services Examination.
Retrieves previous year question (PYQ) chunks from the vector store, parses individual
PYQ items, dynamically classifies their structural patterns and option formats, and
builds subject-specific pattern guidance for MCQ generation.
"""
import re
from collections import Counter
from typing import Any, Dict, List, Optional

from test_series.services.vector_store_service import query_vector_store

# Canonical UPSC Question Templates & Patterns
UPSC_PATTERNS: List[Dict[str, Any]] = [
    {
        "type": "Statement_Based_Multi",
        "label": "UPSC Multi-Statement Combination",
        "description": "Consider the following statements... Which of the statements given above are correct?",
        "stem_template": (
            "With reference to {topic}, consider the following statements:\n"
            "1. {statement_1}\n2. {statement_2}\n3. {statement_3}\n"
            "Which of the statements given above are correct?"
        ),
        "option_format": ["1 and 2 only", "2 and 3 only", "1 and 3 only", "1, 2 and 3"],
    },
    {
        "type": "Statement_Based_2",
        "label": "UPSC 2-Statement Evaluation",
        "description": "Consider the following statements (1 and 2)... Both 1 and 2 / Neither 1 nor 2",
        "stem_template": (
            "With reference to {topic}, consider the following statements:\n"
            "1. {statement_1}\n2. {statement_2}\n"
            "Which of the statements given above is/are correct?"
        ),
        "option_format": ["1 only", "2 only", "Both 1 and 2", "Neither 1 nor 2"],
    },
    {
        "type": "Pair_Matching",
        "label": "UPSC Pair Matching (How Many Pairs)",
        "description": "Consider the following pairs... How many of the pairs given above are correctly matched?",
        "stem_template": (
            "Consider the following pairs:\n"
            "1. {item_1} - {desc_1}\n2. {item_2} - {desc_2}\n3. {item_3} - {desc_3}\n"
            "How many of the pairs given above are correctly matched?"
        ),
        "option_format": ["Only one pair", "Only two pairs", "All three pairs", "None"],
    },
    {
        "type": "Negative_Statement",
        "label": "UPSC Negative Statement Identification",
        "description": "Which of the following statements ... is NOT correct?",
        "stem_template": "Which of the following statements regarding {topic} is NOT correct?",
        "option_format": ["Statement A", "Statement B", "Statement C", "Statement D"],
    },
    {
        "type": "Chronological_Sequence",
        "label": "UPSC Chronological Sequence",
        "description": "Consider the following events... What is the correct chronological sequence?",
        "stem_template": (
            "Consider the following events/developments related to {topic}:\n"
            "1. {event_1}\n2. {event_2}\n3. {event_3}\n4. {event_4}\n"
            "What is the correct chronological sequence?"
        ),
        "option_format": ["2 - 4 - 3 - 1", "4 - 2 - 1 - 3", "2 - 3 - 4 - 1", "3 - 2 - 4 - 1"],
    },
    {
        "type": "Assertion_Reason",
        "label": "UPSC Assertion and Reason",
        "description": "Assertion (A) and Reason (R) evaluation",
        "stem_template": (
            "Consider the following Assertion (A) and Reason (R) regarding {topic}:\n"
            "Assertion (A): {assertion}\nReason (R): {reason}\n"
            "Which one of the following is correct in respect of the above statements?"
        ),
        "option_format": [
            "Both (A) and (R) are true and (R) is the correct explanation of (A)",
            "Both (A) and (R) are true but (R) is NOT the correct explanation of (A)",
            "(A) is true but (R) is false",
            "(A) is false but (R) is true",
        ],
    },
    {
        "type": "Cause_and_Consequence",
        "label": "UPSC Cause, Factors & Consequences",
        "description": "Which of the following factors/actions help in or lead to...?",
        "stem_template": (
            "Consider the following factors/actions regarding {topic}:\n"
            "1. {factor_1}\n2. {factor_2}\n3. {factor_3}\n"
            "Which of these contribute to {outcome}?"
        ),
        "option_format": ["1 and 2 only", "2 and 3 only", "1 and 3 only", "1, 2 and 3"],
    },
    {
        "type": "Conceptual_Direct",
        "label": "UPSC Conceptual Analytical Direct",
        "description": "Which one of the following best describes / distinguishes / is responsible for...?",
        "stem_template": "In the context of {topic}, which one of the following statements best describes {concept}?",
        "option_format": ["Option A", "Option B", "Option C", "Option D"],
    },
]

_PATTERN_BY_TYPE: Dict[str, Dict[str, Any]] = {p["type"]: p for p in UPSC_PATTERNS}


def split_pyq_chunk_into_questions(text: str) -> List[str]:
    """
    Split a PYQ text chunk into individual question blocks (preserving stem, options, and answer).
    """
    if not text or not text.strip():
        return []

    cleaned = text.strip()
    # Primary split: explicit "Question <num>" headers (with or without year tag)
    blocks = re.split(r"(?=(?:^|\n)\s*Question\s+\d+\b)", cleaned, flags=re.IGNORECASE)
    question_blocks = [b.strip() for b in blocks if b.strip() and re.search(r"(?:Question\s+\d+|\bQ:|(?:\(A\)|A\)))", b, re.IGNORECASE)]

    if len(question_blocks) <= 1:
        # Secondary split: explicit "Q:" markers
        q_blocks = re.split(r"(?=(?:^|\n)\s*Q(?:uestion)?\s*[:.])", cleaned, flags=re.IGNORECASE)
        filtered = [b.strip() for b in q_blocks if b.strip() and ("(A)" in b or "Answer" in b or "?" in b)]
        if filtered:
            question_blocks = filtered

    if not question_blocks:
        question_blocks = [cleaned]

    return question_blocks


def classify_pyq_question(question_text: str) -> Dict[str, Any]:
    """
    Analyze a single PYQ question block and dynamically classify its pattern, option style,
    and structural cues.
    """
    text = question_text or ""
    lowered = text.lower()

    has_options = bool(re.search(r"\(A\).*\(B\).*\(C\)", text, flags=re.DOTALL))
    numbered_items = re.findall(r"(?:^|\n|\s)([1-4])\.\s+[A-Z]", text)
    has_both_neither = "both 1 and 2" in lowered or "neither 1 nor 2" in lowered
    has_combo_options = bool(re.search(r"\b1\s+and\s+2\s+only\b|\b1,\s*2\s+and\s+3\b", lowered))

    cues: List[str] = []

    if "how many of the pairs" in lowered or "consider the following pairs" in lowered or "correctly matched" in lowered:
        pattern_type = "Pair_Matching"
        cues.append("pair_matching_stem")
    elif "chronological" in lowered or re.search(r"\b[1-4]\s*-\s*[1-4]\s*-\s*[1-4]\s*-\s*[1-4]\b", lowered):
        pattern_type = "Chronological_Sequence"
        cues.append("chronological_order")
    elif re.search(r"\bis\s+not\s+correct\b|\bnot\s+one\s+of\b|\bwhich\s+of\s+the\s+following.*\bnot\b", lowered):
        pattern_type = "Negative_Statement"
        cues.append("negative_elimination")
    elif "assertion (a)" in lowered and "reason (r)" in lowered:
        pattern_type = "Assertion_Reason"
        cues.append("assertion_reason")
    elif has_both_neither:
        pattern_type = "Statement_Based_2"
        cues.append("two_statement_binary")
    elif has_combo_options or ("consider the following" in lowered and len(set(numbered_items)) >= 2):
        if any(w in lowered for w in ("consequence", "curtailing", "factors", "help in", "lead to", "result in")):
            pattern_type = "Cause_and_Consequence"
            cues.append("cause_effect_statements")
        else:
            pattern_type = "Statement_Based_Multi"
            cues.append("multi_statement_combo")
    else:
        pattern_type = "Conceptual_Direct"
        cues.append("direct_analytical_mcq")

    if "with reference to" in lowered:
        cues.append("with_reference_to_opener")
    if "answer:" in lowered or "explanation:" in lowered:
        cues.append("includes_answer_rationale")

    # Detect option style directly from the PYQ text
    if "only one pair" in lowered or "only two pairs" in lowered:
        option_style = "Pair count options (Only one pair / Only two pairs / All three pairs / None)"
    elif has_both_neither:
        option_style = "Binary statement options (1 only / 2 only / Both 1 and 2 / Neither 1 nor 2)"
    elif has_combo_options:
        option_style = "Combination code options (1 and 2 only / 2 and 3 only / 1 and 3 only / 1, 2 and 3)"
    elif re.search(r"\b[1-4]\s*-\s*[1-4]\s*-\s*[1-4]", text):
        option_style = "Sequence ordering options (e.g. 2 - 4 - 3 - 1)"
    elif has_options:
        option_style = "Four full analytical distractor options (A)-(D)"
    else:
        option_style = "Standard 4-option UPSC MCQ (A)-(D)"

    template = _PATTERN_BY_TYPE.get(pattern_type, _PATTERN_BY_TYPE["Conceptual_Direct"])
    return {
        "pattern_type": pattern_type,
        "pattern_label": template["label"],
        "option_style": option_style,
        "cues": cues,
        "text": text,
    }


def _build_dynamic_guidelines(
    subject: str,
    detected_patterns: List[str],
    pattern_counts: Dict[str, int],
    detected_examples: List[Dict[str, Any]],
) -> List[str]:
    """Generate style guidelines derived directly from the parsed PYQ examples."""
    if not detected_examples:
        return []

    guidelines = []
    pattern_summary = ", ".join(f"{ptype} ({pattern_counts[ptype]}x)" for ptype in detected_patterns)
    guidelines.append(f"Observed PYQ pattern distribution for {subject.replace('_', ' ')}: {pattern_summary}.")

    option_styles = []
    for ex in detected_examples:
        ostyle = ex.get("option_style")
        if ostyle and ostyle not in option_styles:
            option_styles.append(ostyle)
    if option_styles:
        guidelines.append(f"Match observed PYQ option structures: {'; '.join(option_styles)}.")

    if "Negative_Statement" in detected_patterns:
        guidelines.append("Include elimination-style negative prompts ('Which of the following statements ... is NOT correct?').")
    if "Pair_Matching" in detected_patterns:
        guidelines.append("Include pair-matching prompts testing entity/concept associations with 'Only one pair / Only two pairs / All three pairs / None'.")
    if "Chronological_Sequence" in detected_patterns:
        guidelines.append("Include chronological/sequence ordering questions testing historical or procedural progression.")
    if "Statement_Based_Multi" in detected_patterns or "Statement_Based_2" in detected_patterns:
        guidelines.append("Frame multi-statement items ('Consider the following statements...') combining 2-3 conceptual propositions with subtle distractors.")
    if "Conceptual_Direct" in detected_patterns:
        guidelines.append("Frame precise analytical direct MCQs ('In the context of...', 'Which one of the following...') avoiding superficial trivia.")

    guidelines.append("Provide concise article/principle-backed explanations matching the PYQ rationale style.")
    return guidelines


def extract_pyq_patterns_for_subject(subject: str, topic: Optional[str] = None) -> Dict[str, Any]:
    """
    Retrieve PYQ chunks from the vector store for the subject, parse individual PYQs,
    dynamically recognize their structural patterns, and return learned pattern guidance.
    """
    query_text = f"UPSC Prelims {subject.replace('_', ' ')} {topic or ''} Question Answer"
    pyq_chunks = query_vector_store(
        query_text=query_text.strip(),
        subject=subject,
        source_type="previous_year_questions",
        n_results=10,
    )

    pyq_samples: List[Dict[str, Any]] = []
    detected_examples: List[Dict[str, Any]] = []
    pattern_counter: Counter = Counter()

    for c in pyq_chunks:
        full_text = (c.get("text") or "").strip()
        if not full_text:
            continue

        doc_name = c.get("document_name", "")
        page_num = c.get("page_number", 1)

        # Preserve full PYQ chunk (bounded generously to keep complete questions & options intact)
        pyq_samples.append({
            "text": full_text[:1800],
            "document": doc_name,
            "page": page_num,
        })

        for q_block in split_pyq_chunk_into_questions(full_text):
            classified = classify_pyq_question(q_block)
            ptype = classified["pattern_type"]
            pattern_counter[ptype] += 1
            detected_examples.append({
                **classified,
                "document": doc_name,
                "page": page_num,
            })

    if pattern_counter:
        detected_patterns = [ptype for ptype, _ in pattern_counter.most_common()]
        pattern_counts = dict(pattern_counter)
        relevant_templates = [_PATTERN_BY_TYPE[p] for p in detected_patterns if p in _PATTERN_BY_TYPE]
    else:
        detected_patterns = []
        pattern_counts = {}
        relevant_templates = []

    style_guidelines = _build_dynamic_guidelines(
        subject=subject,
        detected_patterns=detected_patterns,
        pattern_counts=pattern_counts,
        detected_examples=detected_examples,
    )

    pyq_missing_warning = (
        None
        if detected_examples
        else (
            f"No PYQ PDFs are ingested for subject '{subject}'. "
            "Please upload and ingest Previous Year Questions (PYQs) in Admin -> PDF Ingestion & RAG."
        )
    )

    return {
        "subject": subject,
        "has_pyq_data": bool(detected_examples),
        "detected_patterns": detected_patterns,
        "pattern_counts": pattern_counts,
        "supported_patterns": detected_patterns,
        "pattern_templates": relevant_templates,
        "detected_question_examples": detected_examples,
        "sample_pyq_excerpts": pyq_samples,
        "style_guidelines": style_guidelines,
        "pyq_missing_warning": pyq_missing_warning,
    }


def select_target_pattern_for_question(pyq_guide: Dict[str, Any], q_index: int = 0) -> Optional[Dict[str, Any]]:
    """
    Pick a learned pattern from pyq_guide for question q_index, cycling through the
    subject's detected PYQ patterns. Returns None when no PYQs have been ingested.
    """
    detected = pyq_guide.get("detected_patterns") or []
    if not detected:
        return None

    templates = pyq_guide.get("pattern_templates") or []
    target_type = detected[q_index % len(detected)]
    template = _PATTERN_BY_TYPE.get(target_type) or (templates[0] if templates else {"type": target_type, "label": target_type})

    # Find matching parsed PYQ example(s) for this target pattern
    examples = pyq_guide.get("detected_question_examples") or []
    matching_examples = [ex for ex in examples if ex.get("pattern_type") == target_type]
    if not matching_examples:
        matching_examples = examples

    return {
        **template,
        "is_learned_from_pyq": True,
        "matching_examples": matching_examples[:2],
    }
