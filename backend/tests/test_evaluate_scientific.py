from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts.evaluate_scientific import build_report, load_inputs, response_digest


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def inputs(*, answerable=True, claims=None, context=None, kind="answer", http=200):
    evidence = {"id": "e1", "publication_id": 1, "page_number": 2,
                "quote": "The sample age is 10 Ma.", "chunk_ids": [11]}
    case = {"id": "q1", "split": "development", "document_group": "paper1",
            "question": "What is the age?", "answerable": answerable,
            "allowed_publication_ids": [1] if answerable else [],
            "evidence": [evidence] if answerable else [],
            "required_facts": [{"id": "age", "text": "The age is 10 Ma.",
                                "evidence_ids": ["e1"],
                                "accepted_paraphrases": ["10 million years"],
                                "forbidden_distortions": ["10 Ga"],
                                "context_evidence_groups": [[11]]}] if answerable else []}
    response = {"answer": "The age is 10 Ma.", "answer_blocks": [
        {"text": "The age is 10 Ma.", "source_ids": ["chunk-11"]}],
        "sources": [{"source_id": "chunk-11", "chunk_id": 11,
                     "publication_id": 1, "page_number": 2, "quote": evidence["quote"]}]}
    if claims is None:
        claims = [{"id": "c1", "dedup_key": "age", "block_index": 0,
                   "text": "The age is 10 Ma.", "verdict": "supported",
                   "evidence_ids": ["e1"], "required_fact_ids": ["age"],
                   "citation_supported": True, "reason": "Direct source support."}]
    row = {"id": "q1", "http_status": http, "seconds": 2.0,
           "response": response, "context_chunk_ids": context,
           "source_integrity": [{"source_id": "chunk-11", "valid": True,
                                 "source_sha256": response_digest(response["sources"][0])}],
           "usage": {"prompt_tokens": 10, "completion_tokens": 2, "provider_calls": 2},
           "review": {"response_sha256": response_digest(response), "response_kind": kind,
                      "complete": True, "claims": claims,
                      "non_factual_block_indices": [] if claims else [0]}}
    dataset = {"version": "test-v1", "cases": [case]}
    run = {"mode": "saved_response_replay", "dataset_version": "test-v1",
           "provenance": {"limitations": ["No live run."]}, "results": [row]}
    return dataset, run


def test_correct_fact_metrics_and_missing_context_are_separate():
    dataset, run = inputs()
    report = build_report(dataset, run)
    metrics = report["metrics"]
    assert metrics["factual_precision"] == {"numerator": 1, "denominator": 1, "value": 1.0}
    assert metrics["required_fact_recall"]["value"] == 1.0
    assert metrics["context_fact_coverage"]["value"] is None
    assert report["missing_measurements"]["drafts_before_validation"]
    assert metrics["latency_seconds"]["p95"] == 2.0


def test_duplicate_claims_do_not_inflate_precision_or_recall():
    dataset, run = inputs(context=[11])
    run["results"][0]["review"]["claims"].append(deepcopy(run["results"][0]["review"]["claims"][0]))
    run["results"][0]["review"]["claims"][-1]["id"] = "c2"
    report = build_report(dataset, run)
    assert report["metrics"]["factual_precision"]["denominator"] == 1
    assert report["metrics"]["required_fact_recall"]["numerator"] == 1
    assert report["metrics"]["context_fact_coverage"]["value"] == 1.0


def test_empty_factual_answer_has_no_precision_and_zero_completeness():
    dataset, run = inputs(claims=[], kind="full_refusal", context=[])
    metrics = build_report(dataset, run)["metrics"]
    assert metrics["factual_precision"]["value"] is None
    assert metrics["required_fact_recall"]["value"] == 0.0
    assert metrics["false_full_refusal_rate"]["value"] == 1.0
    assert metrics["context_fact_coverage"]["value"] == 0.0


def test_missing_required_facts_reduce_recall_without_reducing_precision():
    dataset, run = inputs(context=[11])
    dataset["cases"][0]["required_facts"].append({
        "id": "method", "text": "The method is U-Pb.", "evidence_ids": ["e1"],
        "accepted_paraphrases": ["uranium-lead"], "forbidden_distortions": ["K-Ar"],
        "context_evidence_groups": [[11]]})
    metrics = build_report(dataset, run)["metrics"]
    assert metrics["factual_precision"]["value"] == 1.0
    assert metrics["required_fact_recall"]["value"] == 0.5


def test_unanswerable_correct_refusal_is_not_a_scientific_precision_score():
    dataset, run = inputs(answerable=False, claims=[], kind="full_refusal")
    run["results"][0]["response"]["sources"] = []
    run["results"][0]["source_integrity"] = []
    run["results"][0]["response"]["answer_blocks"][0]["source_ids"] = []
    run["results"][0]["review"]["response_sha256"] = response_digest(run["results"][0]["response"])
    metrics = build_report(dataset, run)["metrics"]
    assert metrics["correct_unanswerable_refusal_rate"]["value"] == 1.0
    assert metrics["factual_precision"]["value"] is None


def test_provider_failure_does_not_count_as_scientific_refusal():
    dataset, run = inputs(claims=[], kind="provider_error", http=429)
    metrics = build_report(dataset, run)["metrics"]
    assert metrics["provider_errors"] == 1
    assert metrics["false_full_refusal_rate"]["denominator"] == 0
    assert metrics["required_fact_recall"]["value"] == 0.0


def test_technical_format_failure_is_not_counted_as_scientific_refusal():
    dataset, run = inputs(claims=[], kind="technical_error", http=200)
    row = run["results"][0]
    row["response"]["sources"] = []
    row["source_integrity"] = []
    row["response"]["answer_blocks"][0]["source_ids"] = []
    row["review"]["response_sha256"] = response_digest(row["response"])
    metrics = build_report(dataset, run)["metrics"]
    assert metrics["technical_errors"] == 1 and metrics["provider_errors"] == 0
    assert metrics["false_full_refusal_rate"]["denominator"] == 0
    assert metrics["required_fact_recall"]["value"] == 0.0


def test_unsupported_and_uncertain_claims_are_reported_separately():
    dataset, run = inputs()
    claim = run["results"][0]["review"]["claims"][0]
    claim.update(verdict="uncertain", citation_supported=False, required_fact_ids=[])
    report = build_report(dataset, run)
    assert report["metrics"]["uncertain_claims"] == 1
    assert report["metrics"]["unsupported_claims"] == 0
    assert report["metrics"]["factual_precision"]["value"] == 0.0


@pytest.mark.parametrize("mutation", ["response", "fact_id", "foreign_evidence", "unreviewed_block", "split_leak"])
def test_invalid_annotations_and_split_leakage_are_rejected(mutation):
    dataset, run = inputs()
    if mutation == "response":
        run["results"][0]["response"]["answer"] = "Altered response"
    elif mutation == "fact_id":
        run["results"][0]["review"]["claims"][0]["required_fact_ids"] = ["unknown"]
    elif mutation == "foreign_evidence":
        dataset["cases"][0]["evidence"][0]["publication_id"] = 2
    elif mutation == "unreviewed_block":
        run["results"][0]["review"]["non_factual_block_indices"] = []
        run["results"][0]["review"]["claims"] = []
    else:
        other = deepcopy(dataset["cases"][0])
        other.update(id="q2", split="validation")
        dataset["cases"].append(other)
    with pytest.raises(ValueError):
        build_report(dataset, run)


def test_inputs_are_loaded_without_importing_application_or_connecting_to_db(tmp_path):
    dataset, run = inputs()
    dp, rp = tmp_path / "dataset.json", tmp_path / "run.json"
    dp.write_text(json.dumps(dataset), encoding="utf-8")
    rp.write_text(json.dumps(run), encoding="utf-8")
    assert load_inputs(dp, rp) == (dataset, run)


@pytest.mark.parametrize("context,expected", [([11], 0.0), ([11, 12], 1.0), ([13], 1.0)])
def test_context_coverage_requires_a_complete_evidence_alternative(context, expected):
    dataset, run = inputs(context=context)
    dataset["cases"][0]["evidence"][0]["chunk_ids"] = [11, 12, 13]
    dataset["cases"][0]["required_facts"][0]["context_evidence_groups"] = [[11, 12], [13]]
    assert build_report(dataset, run)["metrics"]["context_fact_coverage"]["value"] == expected


def test_context_alternative_cannot_reference_unrelated_evidence_chunks():
    dataset, run = inputs()
    dataset["cases"][0]["required_facts"][0]["context_evidence_groups"] = [[99]]
    with pytest.raises(ValueError):
        build_report(dataset, run)


@pytest.mark.parametrize("mutation", ["missing", "foreign", "stale_source"])
def test_citation_integrity_must_cover_and_match_exact_returned_sources(mutation):
    dataset, run = inputs()
    row = run["results"][0]
    if mutation == "missing":
        row["source_integrity"] = []
    elif mutation == "foreign":
        row["source_integrity"][0]["source_id"] = "nonexistent"
    else:
        row["response"]["sources"][0]["quote"] = "Changed quote"
        row["review"]["response_sha256"] = response_digest(row["response"])
    with pytest.raises(ValueError):
        build_report(dataset, run)


def test_partial_token_usage_remains_unknown_instead_of_zero():
    dataset, run = inputs()
    run["results"][0]["usage"] = {"provider_calls": 2}
    metrics = build_report(dataset, run)["metrics"]
    assert metrics["provider_calls"] == 2
    assert metrics["prompt_tokens"] is None
    assert metrics["completion_tokens"] is None
    assert metrics["usage_unobserved_questions"] == 1
    assert metrics["usage_missing_fields"]["prompt_tokens"] == 1


def test_one_introduction_chunk_does_not_cover_the_complete_active_mechanism():
    root = Path(__file__).resolve().parents[1] / "evaluation"
    dataset, run = load_inputs(root / "scientific_baseline_v1.json",
                               root / "baselines/scientific_2026_12_10.json")
    row = next(r for r in run["results"] if r["id"] == "article-100-retest")
    row["context_chunk_ids"] = [6027]
    result = next(c for c in build_report(dataset, run)["cases"] if c["id"] == row["id"])
    assert "active_mechanism" not in result["context_covered_fact_ids"]


def test_frozen_initial_baseline_is_complete_and_cli_runs_without_models(tmp_path):
    root = Path(__file__).resolve().parents[2]
    output = tmp_path / "report.json"
    result = subprocess.run([sys.executable, str(root / "backend/scripts/evaluate_scientific.py"),
                             "--split", "all", "--output", str(output)],
                            cwd=tmp_path, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["questions"] == 9
    assert report["metrics"]["answerable_questions"] == 8
    assert report["metrics"]["false_full_refusal_rate"]["numerator"] == 1
    assert report["metrics"]["correct_unanswerable_refusal_rate"]["numerator"] == 1
    assert report["mode"] == "saved_response_replay"
    assert report["metrics"]["provider_calls"] == 33
    assert report["metrics"]["context_fact_coverage"]["value"] is not None
    assert report["provenance"]["source_pdf_hashes_verified"] == 8
