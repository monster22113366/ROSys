"""O03 offline report: report.html, motion.json, summary.md, metadata.json."""
from datetime import datetime, timezone
from pathlib import Path

from rosys.bundle import strict_json, write_bundle

TEMPLATE = Path(__file__).resolve().parents[1] / "assets" / "motion.html"


def summary(doc):
    c = doc["counts"]
    lines = [f"# O03 运动回放 · {doc['capture']['name']}", "",
             "**合成数据，不是实测。**" if doc["capture"]["synthetic"] else "数据来源：O01 实验目录（实测遥测）。", "",
             f"位姿帧 {len(doc['frames']['t'])}（{'已抽取' if doc['frames']['thinned'] else '每个 Legs/IMU 样本一帧'}），"
             f"信号 {len(doc['signals'])} 条（原始分辨率）。", "",
             f"- 关节角实测腿·帧 {c['measured_q']}，未知 {c['unknown_q']}",
             f"- 姿态实测帧 {c['measured_attitude']}，未知 {c['unknown_attitude']}", "", "## 语义", ""]
    lines += [f"- {k}: {v}" for k, v in doc["semantics"].items()]
    lines += ["", "## 各组", ""] + [f"- {g}: {v['count']} 样本，配置 {v['hz']} Hz，无效时间戳 {v['invalid_timestamps']}"
                                    for g, v in doc["groups"].items()]
    return "\n".join(lines) + "\n"


def write_motion_report(doc, out, template=TEMPLATE):
    meta = dict(model=doc["model"], tool=doc["tool"], generated_at=datetime.now(timezone.utc).isoformat(),
                capture=doc["capture"], mjcf_sha256=doc["scene"]["mjcf_sha256"], counts=doc["counts"])
    return write_bundle(out, {"motion.json": strict_json(doc, separators=(",", ":")),
                              "summary.md": summary(doc), "metadata.json": strict_json(meta, indent=2)},
                        template=template, doc=doc)
