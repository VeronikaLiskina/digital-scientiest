import json

import pytest

from app.services.scientific_claims import split_claim_blocks
from app.services.scientific_claims import RemoteClaimVerifier


@pytest.fixture(autouse=True)
async def prepare_test_database():
    yield


def test_lake_abbreviation_does_not_create_a_fragment_claim():
    text = "Рифтинг зародился в центральной части системы (ныне акватория оз. Байкал). Вулканизм смещён от оси рифта."
    assert split_claim_blocks([{"text": text, "source_ids": ["s"]}]) == [
        {"text": "Рифтинг зародился в центральной части системы (ныне акватория оз. Байкал).", "source_ids": ["s"]},
        {"text": "Вулканизм смещён от оси рифта.", "source_ids": ["s"]},
    ]


@pytest.mark.parametrize("quote,supported", [
    ("Seismic tomography constrains low velocity anomalies (Gao et al., 1994; Zhao et al., 2006) and thus expected diapirs/plumes have their origin no deeper than the mantle transition zone.", True),
    ("Seismic tomography constrains low velocity anomalies [...] and thus expected diapirs/plumes have their origin no deeper than the mantle transition zone.", False),
])
async def test_verifier_requires_literal_citations_in_contiguous_evidence(quote, supported):
    class Model:
        async def generate(self, prompt, **kwargs):
            return json.dumps({"verdicts": [{"claim_id": "claim-0", "verdict": "entailment",
                "evidence": [{"source_id": "s", "quote": quote}]}]})

    verdicts = await RemoteClaimVerifier(Model()).verify(
        [{"text": "Diapirs/plumes originate no deeper than the mantle transition zone.", "source_ids": ["s"]}],
        [{"source_id": "s", "quote": "Seismic tomography constrains low velocity anomalies (Gao et al., 1994; Zhao et al., 2006) and thus expected diapirs/plumes have their origin no deeper than the mantle transition zone."}],
    )
    assert verdicts[0].supported is supported
    assert verdicts[0].reason == ("entailment" if supported else "invalid_evidence_quote")
