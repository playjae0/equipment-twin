from eqtwin.sites.base import Proposal, SiteInput
from eqtwin.sites.io_models import OUTPUT_MODELS
from eqtwin.sites.policy import SiteRunner
from eqtwin.sites.registry import MAX_ACTIVE_SITES, SiteRegistry
from eqtwin.sites.resolvers import FixtureResolver, RuleResolver

REG = SiteRegistry.load()


def test_25_sites_loaded_with_contracts():
    assert len(REG) == 25
    assert [s.number for s in REG.all()] == list(range(1, 26))
    assert len(REG) <= MAX_ACTIVE_SITES
    for s in REG.all():
        assert s.output in OUTPUT_MODELS
        REG.output_model(s.id).model_json_schema()
        REG.scorer(s.id)
        REG.validator(s.id)
        if "llm" in s.resolvers:
            assert s.prompt


def ctx_for(site_id):
    return {k: None for k in REG.get(site_id).requires}


def test_rule_accepts_when_valid_and_confident():
    rules = RuleResolver({"S20": lambda s, i: Proposal(output={"type": "prismatic", "axis": [1, 0, 0]}, confidence=0.95)})
    r = SiteRunner(REG, {"rule": rules}, overrides={"S20": ["rule", "human"]})
    d = r.run(SiteInput(site_id="S20", scope_id="unit:U02", context=ctx_for("S20")))
    assert d.accepted and d.output.type == "prismatic"
    assert d.call.needs_human_check  # S20은 사람 확인 필수 자리


def test_invalid_output_falls_through_to_human_queue():
    rules = RuleResolver({"S20": lambda s, i: Proposal(output={"type": "prismatic", "axis": [1, 1, 0]}, confidence=0.99)})
    r = SiteRunner(REG, {"rule": rules}, overrides={"S20": ["rule", "human"]})
    inp = SiteInput(site_id="S20", scope_id="unit:U02", context=ctx_for("S20"))
    d = r.run(inp)
    assert not d.accepted and d.queued_key
    assert r.log.calls[0].errors  # 검증 오류 기록
    r.queue.answer(d.queued_key, {"type": "prismatic", "axis": [1, 0, 0]})
    d2 = r.run(inp)
    assert d2.accepted and d2.call.resolver == "human"


def test_low_confidence_not_accepted():
    rules = RuleResolver({"S01": lambda s, i: Proposal(output={"sheet_type": "ga"}, confidence=0.3)})
    r = SiteRunner(REG, {"rule": rules}, overrides={"S01": ["rule"]})
    d = r.run(SiteInput(site_id="S01", scope_id="sheet:a", context=ctx_for("S01")))
    assert not d.accepted


def test_fixture_and_scorer():
    truth = {"type": "revolute", "axis": [0, 0, 1]}
    fx = FixtureResolver({("S20", "unit:U05"): truth})
    r = SiteRunner(REG, {"fixture": fx}, overrides={"S20": ["fixture"]})
    d = r.run(SiteInput(site_id="S20", scope_id="unit:U05", context=ctx_for("S20")))
    assert d.accepted
    assert REG.scorer("S20")(d.output, truth) == 1.0


def test_missing_required_input_raises():
    import pytest
    r = SiteRunner(REG, {})
    with pytest.raises(KeyError):
        r.run(SiteInput(site_id="S07", scope_id="sheet:a", context={}))


def test_alias_lookup_and_active_cap():
    import pytest
    from eqtwin.sites.registry import RegistryError
    base = REG.get("S07")
    merged = base.model_copy(update={"aliases": ["S99"]})
    others = [s for s in REG.all() if s.id != "S07"]
    reg2 = SiteRegistry(others + [merged])
    assert reg2.get("S99").id == "S07"   # 병합된 옛 id로 조회
    extra = [base.model_copy(update={"id": f"X{i:02d}", "number": 100 + i, "aliases": []}) for i in range(6)]
    with pytest.raises(RegistryError):
        SiteRegistry(list(REG.all()) + extra)  # 31개 > 상한 30
