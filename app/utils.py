import sys
import yaml
from pathlib import Path
from datetime import datetime, timezone, date
from typing import Any, Dict, List

def die(msg: str, code: int = 2):
    print(f"[ERR] {msg}", file=sys.stderr)
    sys.exit(code)

def load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        die(f"Файл {path} не является YAML-объектом верхнего уровня (ожидается mapping).")
    return data

def parse_when(s: str | None) -> datetime:
    if not s:
        return datetime.now(timezone.utc)
    try:
        if "T" in s or s.endswith("Z"):
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        elif " " in s:
            from datetime import datetime as dts
            dt = dts.strptime(s, "%Y-%m-%d %H:%M")
        else:
            from datetime import datetime as dts
            dt = dts.strptime(s, "%Y-%m-%d")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception as e:
        die(f"Неверный формат даты/времени: '{s}': {e}")

def iter_yaml_files(folder: Path) -> List[Path]:
    files: List[Path] = []
    for p in folder.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".yml", ".yaml"):
            files.append(p)
    files.sort(key=lambda p: str(p.relative_to(folder)))
    return files
