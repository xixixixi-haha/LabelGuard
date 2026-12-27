"""Offline checks for the boundary between missing and rejected generation."""
import pytest

from test_agent import Synthetic, batch, call, payload, send
from test_natural import energy, rows, run, structure
from test_tools import field, num, product
from test_verifier import draft, trace


@pytest.mark.parametrize("make,unmarked,marked", [
    (structure, "每100克碳水提供1430千焦。", "每100克碳水提供约1430千焦。"),
    (structure, "碳水占三项估算总量的82%。", "碳水约占三项估算总量的82%。"),
    (energy, "每100克约1736千焦415千卡。", "每100克1736千焦约415千卡。"),
])
def test_rounding_is_bound_to_each_number_during_failed_repair(make, unmarked, marked):
    valid = make(marked)
    bad = make(unmarked)
    result, model = run(bad, valid, repair=draft(bad))
    assert result["claims"] == [valid]
    assert result["status"] == "partial" and len(model.sent) == 3
    assert trace(result, "verify") == [("verify", "error"), ("reverify", "error")]


def test_no_draft_is_distinct_from_a_rejected_draft():
    # Both non-tool rounds violate the protocol. No draft reaches the verifier.
    def missing(items):
        model = Synthetic(draft(), batch(call()), batch(call()))
        body = payload(task="follow_up", question="减脂看热量", labels=[product(*items)])
        result = send(body, model)
        assert len(model.sent) == 3 and result["status"] == "partial"
        assert not trace(result, "verify")
        return result["claims"]

    summary = missing(rows())
    assert any("约415千卡" in c["text"] for c in summary)
    assert any("82%" in c["text"] and "估算" in c["text"] for c in summary)
    serving, = missing([num("energy", 1527, "kJ", "per_serving", 76, nrv_percent=18)])
    assert all(s in serving["text"] for s in ("每份", "1527", "每100 g", "约2009"))
    only_energy, = missing(rows() + [field("麦芽糖醇")])
    assert "LG_ENERGY_SPLIT" not in only_energy["evidence"][0]["rule_ids"]
    assert not missing([num("energy", 1736, "kJ"), num("energy", 50, "kJ", "per_100ml")])
