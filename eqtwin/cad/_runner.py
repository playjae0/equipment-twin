SAFE_BUILTINS = ("abs all any bool dict divmod enumerate filter float frozenset int isinstance len list map max min "
                 "pow print range reversed round set slice sorted str sum tuple zip True False None "
                 "ValueError TypeError ZeroDivisionError Exception ArithmeticError IndexError KeyError").split()


def to_shape(res, cq):
    if isinstance(res, cq.Workplane):
        vals = [v for v in res.vals() if isinstance(v, cq.Shape)]
        if not vals:
            raise ValueError("build()가 돌려준 Workplane에 형상이 없음")
        return vals[0] if len(vals) == 1 else cq.Compound.makeCompound(vals)
    if isinstance(res, cq.Assembly):
        return res.toCompound()
    if isinstance(res, cq.Shape):
        return res
    raise TypeError(f"build()는 cadquery Workplane·Shape·Assembly를 돌려줘야 함({type(res).__name__})")
