import re
from pathlib import Path
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class UiError(ValueError):
    pass


def safe_name(name: str, fallback: str = "upload") -> str:
    """경로 구분자·예약 문자를 뺀 이름 1단계. 상위 폴더 이동(..)이나 절대 경로가 되지 않는다."""
    n = Path(str(name).replace("\\", "/")).name
    n = _BAD_NAME.sub("_", n).strip().strip(".")
    return n[:120] or fallback
