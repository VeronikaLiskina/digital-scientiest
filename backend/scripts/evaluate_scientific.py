"""Evaluate reviewed scientific answers offline, without calling application code.

This is a saved-response replay, not an LLM judge or a live quality benchmark.
Semantic labels are explicit, response-bound reviewer annotations. Keywords and
the presence of a citation never establish scientific correctness automatically.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any


EVALUATION_DIR = Path(__file__).resolve().parents[1] / "evaluation"
DEFAULT_DATASET = EVALUATION_DIR / "scientific_baseline_v1.json"
DEFAULT_RUN = EVALUATION_DIR / "baselines/scientific_2026_12_10.json"


def response_digest(response: dict[str, Any]) -> str:
    raw = json.dumps(response, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def ratio(numerator: int, denominator: int) -> dict[str, Any]:
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def _unique(items: list[dict[str, Any]], field: str, label: str) -> dict[str, dict[str, Any]]:
    result = {}
    for item in items:
        key = item.get(field)
        if not isinstance(key, str) or not key or key in result:
            raise ValueError(f"Missing or duplicate {label}: {key!r}")
        result[key] = item
    return result


def _validate(dataset: dict, run: dict) -> None:
    if not dataset.get("version") or dataset["version"] != run.get("dataset_version"):
        raise ValueError("Dataset/run version mismatch")
    if run.get("mode") != "saved_response_replay":
        raise ValueError("Expected an explicitly identified saved_response_replay")
    cases = _unique(dataset["cases"], "id", "case ID")
    rows = _unique(run["results"], "id", "response ID")
    if not cases or set(cases) != set(rows):
        raise ValueError("The run must contain exactly the dataset cases")
    document_splits: dict[str, str] = {}
    publication_splits: dict[int, str] = {}
    for cid, case in cases.items():
        split = case["split"]
        if split not in ("development", "validation") or not case.get("question"):
            raise ValueError(f"Invalid split/question: {cid}")
        if type(case.get("answerable")) is not bool:
            raise ValueError(f"answerable must be boolean: {cid}")
        group = case.get("document_group")
        if not isinstance(group, str) or not group:
            raise ValueError(f"Missing document family: {cid}")
        if document_splits.setdefault(group, split) != split:
            raise ValueError(f"Document family crosses dataset splits: {group}")
        allowed = case["allowed_publication_ids"]
        if (len(allowed) != len(set(allowed)) or
                any(type(pid) is not int or pid <= 0 for pid in allowed)):
            raise ValueError(f"Invalid publication scope: {cid}")
        for pid in allowed:
            if publication_splits.setdefault(pid, split) != split:
                raise ValueError(f"Publication crosses dataset splits: {pid}")
        evidence = _unique(case["evidence"], "id", "evidence ID")
        facts = _unique(case["required_facts"], "id", "required fact ID")
        if case["answerable"] != bool(facts) or case["answerable"] and not evidence:
            raise ValueError(f"Answerability/facts/evidence disagree: {cid}")
        for ev in evidence.values():
            if (ev["publication_id"] not in allowed or type(ev["page_number"]) is not int
                    or ev["page_number"] < 1 or not ev["quote"].strip()
                    or any(type(chunk) is not int or chunk <= 0 for chunk in ev["chunk_ids"])):
                raise ValueError(f"Invalid evidence provenance: {cid}")
        for fact in facts.values():
            if (not fact.get("text") or not fact.get("evidence_ids")
                    or not set(fact["evidence_ids"]) <= evidence.keys()
                    or not fact.get("accepted_paraphrases") or not fact.get("forbidden_distortions")):
                raise ValueError(f"Invalid required fact: {cid}")
            groups = fact.get("context_evidence_groups")
            if not isinstance(groups, list) or any(
                not isinstance(group, list) or not group or len(group) != len(set(group))
                or any(type(chunk) is not int or chunk <= 0 for chunk in group)
                for group in groups
            ):
                raise ValueError(f"Invalid complete context evidence alternatives: {cid}")
            allowed_chunks = {chunk for eid in fact["evidence_ids"] for chunk in evidence[eid]["chunk_ids"]}
            if any(not set(group) <= allowed_chunks for group in groups):
                raise ValueError(f"Context alternative references unrelated evidence chunks: {cid}")
        row = rows[cid]
        if type(row.get("http_status")) is not int or not 100 <= row["http_status"] <= 599:
            raise ValueError(f"Invalid HTTP status: {cid}")
        seconds = row.get("seconds")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"Invalid latency: {cid}")
        review, response = row["review"], row["response"]
        if review.get("complete") is not True or review.get("response_sha256") != response_digest(response):
            raise ValueError(f"Review is incomplete or bound to a different response: {cid}")
        kind = review["response_kind"]
        if kind not in ("answer", "partial_answer", "full_refusal", "provider_error", "technical_error"):
            raise ValueError(f"Unknown response kind: {cid}")
        if (row["http_status"] >= 400) != (kind == "provider_error"):
            raise ValueError(f"HTTP failure misclassified as a scientific answer/refusal: {cid}")
        sources = _unique(response.get("sources", []), "source_id", "returned source ID")
        integrity = _unique(row.get("source_integrity", []), "source_id", "integrity source ID")
        if sources.keys() != integrity.keys():
            raise ValueError(f"Integrity checks must cover exactly the returned sources: {cid}")
        for sid, source in sources.items():
            check = integrity[sid]
            if type(check.get("valid")) is not bool or check.get("source_sha256") != response_digest(source):
                raise ValueError(f"Integrity check is bound to a different source snapshot: {cid}")
        usage = row.get("usage", {})
        if not isinstance(usage, dict) or any(
            key in usage and (type(usage[key]) is not int or usage[key] < 0)
            for key in ("provider_calls", "prompt_tokens", "completion_tokens")
        ):
            raise ValueError(f"Invalid observed provider usage: {cid}")
        claims = _unique(review["claims"], "id", "claim ID")
        blocks = response.get("answer_blocks", [])
        covered_blocks = set()
        seen_claims = {}
        for claim in claims.values():
            index = claim["block_index"]
            if (type(index) is not int or not 0 <= index < len(blocks) or
                    not claim.get("text") or claim["text"] not in blocks[index]["text"]):
                raise ValueError(f"Claim does not occur in its response block: {cid}")
            if claim["verdict"] not in ("supported", "unsupported", "uncertain"):
                raise ValueError(f"Invalid scientific verdict: {cid}")
            if not set(claim["evidence_ids"]) <= evidence.keys() or not set(claim["required_fact_ids"]) <= facts.keys():
                raise ValueError(f"Claim references unknown evidence/facts: {cid}")
            if claim["verdict"] == "supported" and not claim["evidence_ids"]:
                raise ValueError(f"Supported claim has no evidence: {cid}")
            if type(claim.get("citation_supported")) is not bool or not claim.get("reason"):
                raise ValueError(f"Missing citation review/reason: {cid}")
            if not claim.get("dedup_key"):
                raise ValueError(f"Missing semantic deduplication key: {cid}")
            signature = (claim["verdict"], frozenset(claim["required_fact_ids"]), claim["citation_supported"])
            if seen_claims.setdefault(claim["dedup_key"], signature) != signature:
                raise ValueError(f"Conflicting duplicate claim annotations: {cid}")
            covered_blocks.add(index)
        non_factual = review.get("non_factual_block_indices", [])
        if (any(type(i) is not int or not 0 <= i < len(blocks) for i in non_factual)
                or set(non_factual) & covered_blocks
                or covered_blocks | set(non_factual) != set(range(len(blocks)))):
            raise ValueError(f"Response has unreviewed/contradictory block labels: {cid}")
        if kind in ("full_refusal", "provider_error", "technical_error") and claims:
            raise ValueError(f"Refusal/provider failure cannot contain annotated scientific claims: {cid}")
        context = row.get("context_chunk_ids")
        if context is not None and (not isinstance(context, list) or
                any(type(i) is not int or i <= 0 for i in context)):
            raise ValueError(f"Invalid context IDs: {cid}")


def load_inputs(dataset_path: Path, run_path: Path) -> tuple[dict, dict]:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    run = json.loads(run_path.read_text(encoding="utf-8"))
    _validate(dataset, run)
    return dataset, run


def _case_result(case: dict, row: dict) -> dict:
    unique = {claim["dedup_key"]: claim for claim in row["review"]["claims"]}
    claims = list(unique.values())
    covered = {fid for claim in claims if claim["verdict"] == "supported" for fid in claim["required_fact_ids"]}
    context = row.get("context_chunk_ids")
    context_facts = None if context is None else [f["id"] for f in case["required_facts"]
        if any(set(group) <= set(context) for group in f["context_evidence_groups"])]
    return {"id": case["id"], "split": case["split"], "answerable": case["answerable"],
            "response_kind": row["review"]["response_kind"], "http_status": row["http_status"],
            "seconds": row["seconds"], "required_facts": len(case["required_facts"]),
            "covered_required_fact_ids": sorted(covered),
            "context_covered_fact_ids": context_facts,
            "claims": dict(Counter(c["verdict"] for c in claims)),
            "unique_claims": len(claims), "citation_supported_claims": sum(c["citation_supported"] for c in claims),
            "source_integrity": row.get("source_integrity", []),
            "returned_sources": len(row["response"].get("sources", [])),
            "usage": row.get("usage", {}), "estimated_cost_rub": row.get("estimated_cost_rub"),
            "old_review_score": row.get("old_review_score")}


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    pos = (len(values) - 1) * q
    low, high = math.floor(pos), math.ceil(pos)
    return values[low] + (values[high] - values[low]) * (pos - low)


def _metrics(rows: list[dict]) -> dict:
    answerable = [r for r in rows if r["answerable"]]
    completed = [r for r in rows if r["http_status"] < 400 and r["response_kind"] != "technical_error"]
    completed_answerable = [r for r in completed if r["answerable"]]
    negatives = [r for r in completed if not r["answerable"]]
    claims = sum(r["unique_claims"] for r in rows)
    supported = sum(r["claims"].get("supported", 0) for r in rows)
    context_observed = [r for r in answerable if r["context_covered_fact_ids"] is not None]
    integrity = [entry for r in rows for entry in r["source_integrity"]]
    usage = [r["usage"] for r in rows]
    usage_fields = ("provider_calls", "prompt_tokens", "completion_tokens")
    missing_usage = {key: sum(key not in item for item in usage) for key in usage_fields}
    totals = {key: sum(item[key] for item in usage) if not missing_usage[key] else None
              for key in usage_fields}
    return {"questions": len(rows), "answerable_questions": len(answerable),
            "factual_precision": ratio(supported, claims),
            "required_fact_recall": ratio(sum(len(r["covered_required_fact_ids"]) for r in answerable),
                                          sum(r["required_facts"] for r in answerable)),
            "citation_support": ratio(sum(r["citation_supported_claims"] for r in rows), claims),
            "citation_provenance": ratio(sum(e["valid"] is True for e in integrity), len(integrity)),
            "false_full_refusal_rate": ratio(sum(r["response_kind"] == "full_refusal" for r in completed_answerable), len(completed_answerable)),
            "correct_unanswerable_refusal_rate": ratio(sum(r["response_kind"] == "full_refusal" and r["returned_sources"] == 0 for r in negatives), len(negatives)),
            "context_fact_coverage": ratio(sum(len(r["context_covered_fact_ids"]) for r in context_observed),
                                           sum(r["required_facts"] for r in context_observed)),
            "context_unobserved_questions": len(answerable) - len(context_observed),
            "unsupported_claims": sum(r["claims"].get("unsupported", 0) for r in rows),
            "uncertain_claims": sum(r["claims"].get("uncertain", 0) for r in rows),
            "provider_errors": sum(r["http_status"] >= 400 for r in rows),
            "technical_errors": sum(r["response_kind"] == "technical_error" for r in rows),
            "latency_seconds": {"n": len(rows), "p50": _quantile([r["seconds"] for r in rows], 0.5),
                                "p95": _quantile([r["seconds"] for r in rows], 0.95), "method": "linear interpolation"},
            "scientific_latency_seconds": {"n": len(answerable),
                "p50": _quantile([r["seconds"] for r in answerable], 0.5),
                "p95": _quantile([r["seconds"] for r in answerable], 0.95)},
            **totals,
            "usage_unobserved_questions": sum(any(key not in u for key in usage_fields) for u in usage),
            "usage_missing_fields": missing_usage,
            "estimated_cost_rub": sum(r["estimated_cost_rub"] for r in rows)
                if rows and all(r["estimated_cost_rub"] is not None for r in rows) else None}


def build_report(dataset: dict, run: dict, *, split: str = "development") -> dict:
    _validate(dataset, run)
    if split not in ("development", "validation", "all"):
        raise ValueError("Unsupported split")
    source_rows = {r["id"]: r for r in run["results"]}
    rows = [_case_result(case, source_rows[case["id"]]) for case in dataset["cases"]
            if split == "all" or case["split"] == split]
    if not rows:
        raise ValueError("No cases selected")
    return {"mode": "saved_response_replay", "dataset_version": dataset["version"],
            "split": split, "questions": len(rows), "metrics": _metrics(rows),
            "by_split": {name: _metrics([r for r in rows if r["split"] == name])
                         for name in sorted({r["split"] for r in rows})},
            "provenance": run["provenance"],
            "missing_measurements": {
                "drafts_before_validation": "Draft texts were not retained; hashes cannot recover their facts.",
                "validator_false_rejections": "Requires the original rejected claims and independent evidence review.",
                "validator_false_acceptances": "Unsupported and uncertain final claims are reported separately; drafts are unavailable.",
                "live_baseline": "This scoring step reads saved responses; any preceding live collection is described in provenance."},
            "cases": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--run", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--split", choices=("development", "validation", "all"), default="development")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        dataset, run = load_inputs(args.dataset, args.run)
        report = build_report(dataset, run, split=args.split)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    if args.output.resolve() in (args.dataset.resolve(), args.run.resolve()):
        parser.error("Output must not overwrite the dataset or saved run")
    report["created_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["input_hashes"] = {"dataset_sha256": hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
                              "saved_run_sha256": hashlib.sha256(args.run.read_bytes()).hexdigest(),
                              "evaluator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": report["mode"], "split": args.split, "questions": report["questions"],
                      "factual_precision": report["metrics"]["factual_precision"],
                      "required_fact_recall": report["metrics"]["required_fact_recall"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
