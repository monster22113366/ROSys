"""Atomic publication of a multi-file report directory (shared by O03/O04; O02 keeps its own path rules)."""
import json
import os
import shutil
import tempfile
from pathlib import Path

from rosys.memory.report import MARKER, render


def strict_json(value, **kw):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, **kw)


def write_bundle(out, files, template=None, doc=None):
    """files: {name: text}. If template is given, report.html is rendered from it with ``doc`` embedded."""
    given = Path(out)
    if given.is_symlink() or given.exists():
        raise FileExistsError(f"输出目录已存在或是符号链接: {given}")
    payload = dict(files)
    if template is not None:
        text = Path(template).read_text(encoding="utf-8") if Path(template).is_file() else None
        if text is None:
            raise FileNotFoundError(f"缺少预构建模板 {template}。运行 scripts/node-env npm run build 后重试")
        payload["report.html"] = render(doc, text)
    target = given.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".rosys-", dir=target.parent))
    try:
        for name, data in payload.items():
            with open(stage / name, "w", encoding="utf-8") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
        os.rename(stage, target)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return target


__all__ = ["write_bundle", "strict_json", "MARKER"]
