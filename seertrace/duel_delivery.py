"""Complete the frozen SeerJAX observation table from verified private duels, offline."""

import argparse
import csv
import io
import os
from collections import Counter
from pathlib import Path

from . import duel_batch, probes
from .duel_batch_review import load
from .duel_report import csv_file
from .resource_audit import write
from .storage import check, decode, digest, encode, lines

REMAINING = {"D0", "D1", "D2", "D3", "J0", "J1", "J2", "K1", "K5", "M0", "M1", "W0", "W1"}
SKIPPED = {"K1", "K5"}
ROLES = {"A": "player", "B": "enemy"}
# Name correspondence only. Leave raw status vectors untouched. The client uses
# AbstractEffectInfo.statusDict, Fight Lab uses simulator/statuses.mjs.
STATUSES = (
    (0, "麻痹", 5),
    (6, "害怕", 7),
    (7, "疲惫", 6),
    (20, "失明", 18),
    (21, "抵抗异常", None),
    (22, "焚烬", 20),
    (29, "失神", 15),
)
NOTE = {
    "K": "同一个体实装 2150，未确认能保持面板、形态和技能切到 748，依操作单跳过",
    "D": "主副位及接管无独立画面，仅观察两种入场下的结算",
    "W": "仅保留击倒前及击倒当回合的攻击，末回合后不补齐",
    "M": "原配对 A 速度 467 高于 B 的 205，B 在第二回合倒下",
    "J": "A 暂卸三枚刻印和晨曦束腰，开场速度 332 对 342。按状态与命中分层",
    "J2": "仅有汇总伤害，无法判别段数",
    "X": "补充配对改用另一只妙时天女和云盈，B 有魂印 1888，单独统计",
}


def note(g):
    if g in SKIPPED:
        return NOTE["K"]
    if g in REMAINING or g in duel_batch.SUPPLEMENT:
        return NOTE.get(g, NOTE[g[0]])
    return ""


def observations(template, sources, turns):
    entries = csv.DictReader(io.StringIO(template.decode("utf-8-sig")))
    result = []
    for r in entries:
        g, n, t, role = r["组别"], int(r["局号"]), int(r["回合"]), r["记录侧"]
        s = ROLES[role]
        source = sources.get((g, n))
        r.update({"双方提交中的本方操作": "", "结算技能编号": "", "攻击次数字段": "", "覆盖": ""})
        r["偏离原因"] = note(g)
        result.append(r)
        if not source:
            check(g in SKIPPED, "missing scheduled game")
            r["覆盖"] = "按条件跳过"
            continue
        host = "A" if source["host"] == "player" else "B"
        check(r["计划建房"] == host, "wrong host")
        r["实测房主"] = host
        r["客户端版本"] = source["client"]
        r["证据时间与路径"] = f"{source['seated_at']} {source['run']}/{source['match']}"
        r["回放对应依据"] = source["replay"]["match_id"]
        row = turns.get((g, n, t))
        if row is None or not row["window"]:
            check(g in {"W0", "W1", "M0", "M1", "J0", "J1"}, "unexpected short window")
            r["覆盖"] = "已提前击倒"
            continue
        [(j, b)] = [(j, v) for j, v in enumerate(row["blocks"], 1) if v["side"] == s]
        before = row["before"][s]
        r["双方提交中的本方操作"] = encode(row["submitted"][s])
        r["结算技能编号"] = b["skill_id"]
        r["攻击次数字段"] = b["atk_times"]
        r["覆盖"] = "双端及回放"
        r["出手顺序与未执行提示"] = f"结算块 {j}"
        if before["max_hp"]:
            r["行动前HP及上限"] = f"{before['hp']} / {before['max_hp']}"
        if "pp" in before:
            r["行动前全部PP"] = encode(before["pp"])
        r["红伤与暴击段"] = encode({k: b[k] for k in ("hurt", "crit")})
        r["其他伤害与护盾"] = encode({"real_hurt": b["real_hurt"]})
        r["回血与吸取"] = encode({"gain_raw": b["gain_raw"]})
        r["状态与层数"] = encode({k: b[k] for k in ("statuses", "signs", "stages") if k in b})
        if b["max_hp"]:
            r["结算HP及上限"] = f"{b['hp']} / {b['max_hp']}"
        if "pp" in b:
            r["结算全部PP"] = encode(b["pp"])
    return result


def make(handoff, evidence, out):
    raw = (handoff / "sha256.json").read_bytes()
    expected = duel_batch.profile()["manifest"]
    check(digest(raw) == expected, "unrecognized handoff")
    template = probes._checked(handoff, decode(raw), "observations-blank.csv")
    report = load(evidence / "summary.json")
    names = {"hp.csv", "windows.csv", "turns.jsonl"}
    check(
        report["schema"] == "seertrace.calibration-evidence/v1" and set(report["files"]) == names,
        "unexpected report",
    )
    files = {n: probes._checked(evidence, report["files"], n) for n in names}
    sources = {(r["group"], r["trial"]): r for r in report["sources"]}
    turns = {(r["group"], r["trial"], r["turn"]): r for _, r in lines(files["turns.jsonl"])}
    check(
        len(turns) == report["turns"] == sum(r["turns"] for r in sources.values())
        and len(sources) == report["matches"]
        and len({r["replay"]["match_id"] for r in sources.values()}) == len(sources),
        "duplicate or missing data",
    )
    filled = observations(template, sources, turns)
    planned = {(r["组别"], int(r["局号"])) for r in filled}
    check(
        len(planned) == 100
        and {k for k in planned if k not in sources}
        == {(g, n) for g in SKIPPED for n in range(1, 5)},
        "unexpected missing trials",
    )
    checks = []
    for g, n in sorted(planned | sources.keys()):
        r = sources.get((g, n))
        rows = [turns[g, n, i] for i in range(1, r["turns"] + 1)] if r else []
        if r:
            check(r["replay"]["rounds"] == len(rows), "replay length mismatch")
        checks.append(
            {
                "group": g,
                "trial": n,
                "scheduled": (g, n) in planned,
                "batch": "remaining"
                if g in REMAINING
                else "supplement"
                if g in duel_batch.SUPPLEMENT
                else "previous",
                "status": "verified" if r else "skipped",
                "turns": len(rows),
                "observed_turns": sum(t["window"] for t in rows),
                "speed_a": r["lineup"]["player"][0]["stats"]["spd"] if r else None,
                "speed_b": r["lineup"]["enemy"][0]["stats"]["spd"] if r else None,
                "host": r["host"] if r else None,
                "run": r["run"] if r else None,
                "match": r["match"] if r else None,
                "note": note(g),
            }
        )
    counts = Counter(x["batch"] for x in checks if x["status"] == "verified")
    check(counts["remaining"] == 44 and counts["supplement"] == 8, "missing follow-up")
    out.mkdir(mode=0o700)
    for n, data in files.items():
        with (out / n).open("xb") as f:
            f.write(data)
    csv_file(out / "observations.csv", filled)
    csv_file(out / "trials.csv", checks)
    csv_file(
        out / "status-map.csv",
        [{"client_id": a, "label": b, "fight_lab_id": c} for a, b, c in STATUSES],
    )
    write(out / "summary.json", report)
    manifest = {
        "schema": "seertrace.sysid-delivery/v1",
        "split": "development",
        "input_manifest": expected,
        "evidence": evidence.name,
        "scheduled": len(planned),
        "scheduled_verified": len(planned & sources.keys()),
        "groups_skipped": sorted(SKIPPED),
        "verified_by_batch": dict(counts),
        "observations": dict(Counter(x["覆盖"] for x in filled)),
        "sha256": {f.name: digest(f.read_bytes()) for f in sorted(out.iterdir())},
    }
    write(out / "manifest.json", manifest)
    return manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("handoff", "evidence", "out"):
        cli.add_argument(key, type=Path)
    args = cli.parse_args()
    os.umask(0o077)
    print(encode(make(args.handoff, args.evidence, args.out)))


if __name__ == "__main__":
    main()
