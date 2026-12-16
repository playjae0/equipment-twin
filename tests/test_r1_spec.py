import pytest
from pydantic import ValidationError

from eqtwin.spec.schema import EquipmentSpec
from eqtwin.spec.validate import validate_spec


def base_spec(**over):
    d = {
        "equipment": {"id": "EQ", "name": "t"},
        "units": [
            {"id": "U01", "name": "frame", "function_class": "frame", "parent": None,
             "shape": {"kind": "box", "params": {"size": [1000, 500, 400]}}},
            {"id": "U02", "name": "x axis", "function_class": "linear_axis", "parent": "U01",
             "attach": {"pos": [0, 0, 400]},
             "shape": {"kind": "box", "params": {"size": [200, 200, 100]}},
             "joint": {"type": "prismatic", "axis": [1, 0, 0], "range": [0, 800], "home": 0}},
        ],
    }
    d.update(over)
    return EquipmentSpec.model_validate(d)


def test_valid_spec_passes():
    assert validate_spec(base_spec()).ok


def test_roundtrip_json():
    s = base_spec()
    assert EquipmentSpec.model_validate_json(s.model_dump_json()) == s


def test_bad_enum_rejected_by_schema():
    with pytest.raises(ValidationError):
        EquipmentSpec.model_validate({"equipment": {"id": "E", "name": "n"},
                                      "units": [{"id": "U", "name": "n", "shape": {"kind": "sphere"}}]})


@pytest.mark.parametrize("mutate,code", [
    (lambda u: u[1].update(parent="U99"), "PARENT_MISSING"),
    (lambda u: u[0].update(parent="U02"), "CYCLE"),
    (lambda u: u[1]["joint"].update(axis=[1, 1, 0]), "JOINT_AXIS"),
    (lambda u: u[1]["joint"].update(range=[800, 0]), "JOINT_RANGE"),
    (lambda u: u[1]["joint"].update(home=900), "JOINT_HOME"),
    (lambda u: u[1]["shape"].update(params={}), "SHAPE_PARAM"),
    (lambda u: u[1].update(id="U01"), "DUP_ID"),
])
def test_validator_catches(mutate, code):
    d = base_spec().model_dump()
    mutate(d["units"])
    rep = validate_spec(EquipmentSpec.model_validate(d))
    assert code in {i.code for i in rep.issues}
