"""Build a private, reproducible two-account resource comparison. Entirely offline."""

import argparse
import csv
import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import inventory
from .resource_rules import Rules
from .storage import check, digest, encode

MARK_KEYS = ("abilityMark", "skillMark", "commonMark")
SCOPES = {
    "species": "物种编号",
    "max_species": "满级物种编号",
    "skills": "实装技能 ID",
    "mapped": "可读效果序列的技能",
    "effects": "技能效果 ID",
    "variants": "效果与有序参数组合",
    "exact_souls": "魂印严格匹配（物种、魂印）",
    "souls": "魂印宽口径（含唯一编号但缺参考参数）",
    "soul_ids": "严格匹配的魂印 ID",
    "catalog_skills": "所持物种图鉴技能",
    "catalog_souls": "所持物种图鉴魂印组合",
}


def table(path, header, rows):
    with path.open("x", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


def write(path, obj):
    with path.open("x", encoding="utf-8") as stream:
        stream.write(encode(obj) + "\n")


def profile(snapshot, names, rules):
    panels = snapshot["profiles"]
    title, outfit, saved = (panels[k] or {} for k in ("title", "outfit", "lineups"))
    teams, checks = [], {}
    for team in saved.get("teams", []):
        slots = [
            [names.get(key, "unresolved") if key else None, flag] for key, flag in team["slots"]
        ]
        teams.append({**team, "slots": slots})
        if team["id"] == saved["current"]:
            bag = [
                next(
                    (
                        k
                        for k, v in snapshot["locations"].items()
                        if v["location"] == area and v["slot"] == i
                    ),
                    0,
                )
                for area in ("active", "reserve")
                for i in range(1, 7)
            ]
            checks = {
                "order": bag == [key for key, _ in team["slots"]],
                "clothes": sorted(team["clothes"]) == sorted(outfit.get("clothes", [])),
                "title": team["title"] == title.get("title"),
            }
    return {
        **title,
        **outfit,
        "saved_teams": teams,
        "active_team": saved.get("current"),
        "outfit_names": [rules.items.get(str(i)) for i in outfit.get("clothes", [])],
        "checks": checks,
        "potions": [
            {"id": k, "name": rules.items.get(str(k)), "count": v}
            for k, v in sorted(snapshot["items"].items())
        ],
    }


def variant_set(skill):
    # Never call an argument vector a usable variant when any width disagrees.
    if skill["bad_width"] or "unsupported" in skill:
        return set()
    return {(eid, tuple(args)) for eid, args in skill["effects"]}


def add_skills(sets, rules):
    for sid in sets["skills"]:
        row = rules.skill(sid)
        if "unsupported" not in row:
            sets["mapped"].add(sid)
            sets["effects"].update(eid for eid, _ in row["effects"])
            sets["variants"].update(variant_set(row))


def analyze(snapshot, rules):
    alias = snapshot["alias"]
    names = {k: f"{alias}-{i:04d}" for i, k in enumerate(sorted(snapshot["roster"]), 1)}
    marks = {key: f"M{i:05d}" for i, key in enumerate(sorted(snapshot["marks"]), 1)}
    legacy = defaultdict(list)
    for ref, m in snapshot["marks"].items():
        legacy[m[1], m[0]].append(marks[ref])
    scopes = {
        k: {metric: set() for metric in SCOPES} for k in ("all", "max_level", "active", "bags")
    }
    counts, skill_uses, soul_uses = Counter(), Counter(), Counter()
    rows, by_species = [], defaultdict(list)
    for key, pid in snapshot["roster"].items():
        p = snapshot["details"].get(key, snapshot["builds"].get(key))
        location = snapshot["locations"][key]
        area = location["location"]
        book = rules.pets.get(str(pid), {})
        level = snapshot["levels"].get(key)
        labels = ["all"]
        if level == 100:
            labels.append("max_level")
        if area in ("active", "reserve"):
            labels.append("bags")
        if area == "active":
            labels.append("active")
        row = dict(
            schema="seertrace.pet/v1",
            alias=alias,
            instance=names[key],
            species=pid,
            name=book.get("name"),
            type_id=book.get("type"),
            type_name=rules.attributes.get(str(pid)),
            level=level,
            **location,
            memberships=snapshot["members"].get(key, []),
            source=snapshot["sources"].get(key),
            build=None,
            souls=None,
        )
        rows.append(row)
        by_species[pid].append(row)
        counts["level100"] += level == 100
        counts["species_unmapped_instances"] += not book
        for label in labels:
            group = scopes[label]
            group["species"].add(pid)
            if level == 100:
                group["max_species"].add(pid)
            group["catalog_skills"].update(book.get("skills", []))
            group["catalog_souls"].update((pid, i) for i in book.get("soulmarks", []))
        if not p:
            counts["missing_build"] += 1
            continue
        build = {k: v for k, v in p.items() if k not in ("catchTime", *MARK_KEYS)}
        build["nature_label"] = rules.natures.get(p["nature"])
        build["trait_candidates"] = [
            {"index": i, "label": rules.trait(ef)}
            for i, ef in enumerate(p["effects"])
            if ef["status"] == 1
        ]
        build["marks"] = []
        row["build"] = build
        counts["builds"] += 1
        counts["full_hp_pvp"] += p["pvp_curHp"] == p["pvp_hp_total"] > 0
        counts["dv31"] += p["dv"] == 31
        counts["skill_count_conflict"] += p["_skip"] != sum(bool(s["id"]) for s in p["skills"])
        for slot in MARK_KEYS:
            ref = p[slot]
            if not ref:
                build["marks"].append(0)
            elif ref in marks:
                mark = snapshot["marks"][ref]
                build["marks"].append(marks[ref])
                counts["linked_mark_slots"] += 1
                counts["linked_gem_slots"] += bool(mark[12])
                counts["mark_owner_conflicts"] += mark[1] != key
            else:
                counts["unlinked_mark_slots"] += 1
                candidates = legacy.get((key, ref), [])
                counts["single_legacy_candidate"] += len(candidates) == 1
                build["marks"].append({"unresolved": ref, "candidates": candidates})
        souls = rules.souls(p)
        row["souls"] = souls
        counts["with_status5"] += bool(souls)
        counts["with_exact_soul"] += any(s["match"] == "exact" for s in souls)
        for soul in souls:
            counts["soul_" + soul["match"]] += 1
            if soul["soul_id"] is not None:
                pair = (pid, soul["soul_id"])
                soul_uses[pair] += 1
                for label in labels:
                    scopes[label]["souls"].add(pair)
                    if soul["match"] == "exact":
                        scopes[label]["exact_souls"].add(pair)
                        scopes[label]["soul_ids"].add(pair[1])
        for index, skill in enumerate(p["skills"], 1):
            sid = skill["id"]
            if not sid:
                counts["empty_slots"] += 1
                continue
            counts["fifth"] += index == 5
            counts["zero_pp"] += skill["pp"] == 0
            counts["outside_species_pool"] += sid not in book.get("skills", [])
            counts["fifth_off_catalog"] += index == 5 and sid not in book.get("fifth_skills", [])
            skill_uses[sid] += 1
            for label in labels:
                scopes[label]["skills"].add(sid)
    for group in scopes.values():
        add_skills(group, rules)
    all_sets = scopes["all"]
    by_issue = {
        "missing_id": lambda r: r.get("unsupported") == "missing_id",
        "stone": lambda r: r.get("stone"),
        "unsupported": lambda r: r.get("unsupported") == "nonstandard_skill_record",
        "bad_width": lambda r: r["bad_width"],
        "lab_limited": lambda r: r["limitations"],
    }
    details = {}
    for name, flag in by_issue.items():
        ids = sorted(i for i in skill_uses if flag(rules.skill(i)))
        details[name] = {"skills": len(ids), "slots": sum(skill_uses[i] for i in ids), "ids": ids}
    panels = profile(snapshot, names, rules)
    positions = Counter(r["location"] for r in rows)
    listings = Counter(m["listing"] for r in rows for m in r["memberships"])
    variants = Counter(
        rules.soul_rules.get(pair, {}).get("rule", "unclassified")
        for pair in all_sets["exact_souls"]
    )
    summary = {
        "alias": alias,
        "region": snapshot["region"],
        "client_build": snapshot["client_build"],
        "segments": snapshot["segments"],
        "closed": snapshot["closed"],
        "comparisons": snapshot["comparisons"],
        "ui_verified": False,
        "positions": positions,
        "listings": listings,
        "instances": len(rows),
        "profile_total": panels.get("pet_total_field"),
        "outfit": panels["outfit_names"],
        "title": panels.get("title"),
        "count_matches": len(rows) == panels.get("pet_total_field"),
        "extra_listing_rows": sum(listings.values()) + len(snapshot["builds"]) - len(rows),
        "current_team_checks": panels["checks"],
        "saved_teams": len(panels["saved_teams"]),
        "bag_details_checked": len(snapshot["builds"].keys() & snapshot["details"].keys()),
        "species": len(by_species),
        "duplicate_species": sum(len(v) > 1 for v in by_species.values()),
        "total_marks": len(marks),
        "marks_with_gems": sum(bool(m[12]) for m in snapshot["marks"].values()),
        "skill_slots": sum(skill_uses.values()),
        "skill_issues": details,
        "soul_rules_exact": variants,
        "counts": counts,
        "configured_species": sorted(int(i) for i in rules.configured if int(i) in by_species),
        "unknown_species": sorted(i for i in by_species if str(i) not in rules.pets),
    }
    return {
        "summary": summary,
        "scopes": scopes,
        "rows": rows,
        "by_species": by_species,
        "skills": skill_uses,
        "souls": soul_uses,
        "panels": panels,
        "names": names,
        "marks": marks,
    }


def compare(left, right):
    return {
        "first": len(left),
        "second": len(right),
        "both": len(left & right),
        "first_only": len(left - right),
        "second_only": len(right - left),
        "union": len(left | right),
    }


def comparisons(first, second):
    return {
        scope: {
            metric: compare(values, second["scopes"][scope][metric])
            for metric, values in group.items()
        }
        for scope, group in first["scopes"].items()
    }


def configured(side, rules):
    """Compare each loadout and mark on the same level-100 instance."""
    name = side["summary"]["alias"]
    matched = set()
    exact = set()
    for sid, spec in rules.configured.items():
        pid = int(sid)
        for n, slots in enumerate(spec["loadouts"], 1):
            for row in side["by_species"].get(pid) or [None]:
                columns = [name, pid, spec["name"], n, encode(slots), spec["soul"]]
                if not row or not row["build"]:
                    yield columns + [row["instance"] if row else "未持有"] + [None] * 6
                    continue
                skills = [r["id"] for r in row["build"]["skills"]]
                known = [m["soul_id"] for m in row["souls"] if m["match"] == "exact"]
                same = sorted(slots[:4]) == sorted(skills[:4]) and slots[4] == skills[4]
                if same and row["level"] == 100 and known == [spec["soul"]]:
                    matched.add(pid)
                    if slots == skills:
                        exact.add(pid)
                yield columns + [
                    row["instance"],
                    row["level"],
                    encode(skills),
                    encode(known),
                    same,
                    slots == skills,
                    spec["soul"] in known,
                ]
    side["summary"]["loadout_and_soul"] = sorted(matched)
    side["summary"]["ordered_and_soul"] = sorted(exact)
    side["summary"]["absent_configured"] = [
        spec["name"] for sid, spec in rules.configured.items() if int(sid) not in side["by_species"]
    ]


def export_account(out, state, side, rules):
    folder = out / state["alias"]
    folder.mkdir(mode=0o700)
    table(
        folder / "configured.csv",
        [
            "账号",
            "物种ID",
            "物种",
            "方案",
            "目标技能",
            "目标魂印",
            "实例",
            "等级",
            "现有技能",
            "严格匹配魂印",
            "配招一致",
            "槽位也一致",
            "魂印命中",
        ],
        configured(side, rules),
    )
    write(folder / "summary.json", side["summary"])
    write(folder / "profile.json", side["panels"])
    with (folder / "pets.jsonl").open("x", encoding="utf-8") as f:
        for row in side["rows"]:
            print(encode(row), file=f)
    table(
        folder / "marks.csv",
        [
            "实例",
            "刻印ID",
            "关联精灵",
            "孔类型",
            "绑定物种",
            "绑定技能",
            "攻",
            "防",
            "特攻",
            "特防",
            "速",
            "体",
            "宝石ID",
            "位置",
        ],
        (
            [
                side["marks"][key],
                v[0],
                side["names"].get(v[1], "未解析" if v[1] else ""),
                v[2],
                *v[4:],
            ]
            for key, v in state["marks"].items()
        ),
    )

    def pets():
        for row in side["rows"]:
            p = row["build"]
            data = [
                row.get(k)
                for k in ("instance", "location", "slot", "species", "name", "type_name", "level")
            ]
            if p:
                data.extend([p["dv"], p["nature"], p["nature_label"], p["skinId"], p["pvp_curHp"]])
                data.extend(
                    p["pvp_" + k + "_total"]
                    for k in ("hp", "attack", "defence", "s_a", "s_d", "speed")
                )
                for sk in p["skills"]:
                    sid = sk["id"]
                    name = rules.skill(sid).get("name", "待核") if sid else ""
                    data.extend([sid, name, sk["pp"]])
                data.extend(
                    [encode(row["souls"]), encode(p["marks"]), encode(p["trait_candidates"])]
                )
            else:
                data.extend([None] * 29)
            yield data

    table(
        folder / "pets.csv",
        [
            "实例",
            "位置",
            "位次",
            "物种ID",
            "名称",
            "属性",
            "等级",
            "个体",
            "性格ID",
            "性格",
            "皮肤字段",
            "当前PvP体力",
            "体力",
            "攻击",
            "防御",
            "特攻",
            "特防",
            "速度",
        ]
        + [f"技能{i}{k}" for i in range(1, 6) for k in ("ID", "名称", "PP")]
        + ["魂印核对", "三孔刻印", "特性候选"],
        pets(),
    )


def export_shared(out, sides, rules):
    labels = [s["summary"]["alias"] for s in sides]
    scopes = [s["scopes"]["all"] for s in sides]
    species = sorted(set.union(*(s["species"] for s in scopes)))
    skills = sorted(set.union(*(s["skills"] for s in scopes)))
    pairs = sorted(set.union(*(s["catalog_souls"] for s in scopes)))
    table(
        out / "species.csv",
        [
            "物种ID",
            "名称",
            "属性",
            *labels,
            *(a + "满级" for a in labels),
            "图鉴技能（不代表解锁）",
            "图鉴魂印（不代表开启）",
        ],
        (
            [
                pid,
                book.get("name"),
                rules.attributes.get(str(pid)),
                *(len(s["by_species"].get(pid, [])) for s in sides),
                *(sum(r["level"] == 100 for r in s["by_species"].get(pid, [])) for s in sides),
                encode(book.get("skills")),
                encode(book.get("soulmarks")),
            ]
            for pid in species
            for book in [rules.pets.get(str(pid), {})]
        ),
    )
    table(
        out / "skills.csv",
        [
            "技能ID",
            "名称",
            *labels,
            "序列缺失原因",
            "效果与参数（原顺序）",
            "参数宽度冲突",
            "Fight Lab 分段限制",
            "技能石候选",
        ],
        (
            [
                sid,
                row.get("name"),
                *(s["skills"][sid] for s in sides),
                row.get("unsupported"),
                encode(row.get("effects")),
                encode(row["bad_width"]),
                encode(row["limitations"]),
                encode(row.get("stone")),
            ]
            for sid in skills
            for row in [rules.skill(sid)]
        ),
    )
    sources, effect_skills = defaultdict(set), defaultdict(set)
    for sid in skills:
        rule = rules.skill(sid)
        for eid, _ in rule.get("effects", []):
            effect_skills[eid].add(sid)
        for var in variant_set(rule):
            sources[var].add(sid)
    table(
        out / "effects.csv",
        ["效果ID", "描述模板", "声明参数个数", *labels, *(k + "来源技能" for k in labels)],
        (
            [
                eid,
                rules.texts[str(eid)]["info"],
                rules.public["widths"][str(eid)],
                *(int(eid in s["effects"]) for s in scopes),
                *(encode(sorted(moves & s["skills"])) for s in scopes),
            ]
            for eid, moves in sorted(effect_skills.items())
        ),
    )
    table(
        out / "variants.csv",
        ["效果ID", "参数", "描述模板", *labels, "技能ID"],
        (
            [
                eid,
                encode(args),
                rules.texts[str(eid)]["info"],
                *(int((eid, args) in s["variants"]) for s in scopes),
                encode(sorted(source)),
            ]
            for (eid, args), source in sorted(sources.items())
        ),
    )
    table(
        out / "souls.csv",
        [
            "物种ID",
            "名称",
            "魂印ID",
            *labels,
            *(a + "严格匹配" for a in labels),
            "效果ID",
            "参数",
            "规则分类",
            "规则假设",
            "规则条件",
            "描述",
        ],
        (
            [
                pid,
                rules.pets[str(pid)]["name"],
                mid,
                *(s["souls"][pid, mid] for s in sides),
                *(int((pid, mid) in s["exact_souls"]) for s in scopes),
                link.get("effect"),
                encode(link.get("args")),
                rule.get("rule", "unclassified"),
                encode(rule.get("details", {}).get("assumptions")),
                encode(rule.get("details", {}).get("requirements")),
                rules.icons[pid, mid]["tips"],
            ]
            for pid, mid in pairs
            for link in [rules.bindings.get(str(mid), {})]
            for rule in [rules.soul_rules.get((pid, mid), {})]
        ),
    )
    table(
        out / "unresolved-souls.csv",
        ["账号", "实例", "物种ID", "名称", "效果ID", "实测参数", "候选魂印", "状态"],
        (
            [
                row["alias"],
                row["instance"],
                row["species"],
                row["name"],
                sm["effect"],
                encode(sm["args"]),
                encode(sm["candidates"]),
                sm["match"],
            ]
            for s in sides
            for row in s["rows"]
            for sm in (row["souls"] or [])
            if sm["match"] != "exact"
        ),
    )
    table(
        out / "coverage.csv",
        ["范围", "类型", *labels, "共有", "仅" + labels[0], "仅" + labels[1], "并集"],
        (
            [scope, SCOPES[metric], *numbers.values()]
            for scope, group in comparisons(*sides).items()
            for metric, numbers in group.items()
        ),
    )


def markdown(summary, cases):
    a, b = summary["accounts"]
    left, right = a["alias"], b["alias"]
    lines = [
        "# 双号资源审计",
        "",
        "仅供本地复核。以账号别名和本次快照内的实例编号定位精灵。",
        "",
        "## 持有量与现用配置",
        "",
        f"| 项目 | {left} | {right} |",
        "|---|---:|---:|",
    ]

    def add(name, get):
        lines.append(f"| {name} | {get(a)} | {get(b)} |")

    add("资料页总数字段", lambda s: s["profile_total"])
    add("出战 / 待命", lambda s: f"{s['positions']['active']} / {s['positions']['reserve']}")
    add(
        "普通仓库 / 精英收藏 / 派遣",
        lambda s: " / ".join(str(s["positions"][k]) for k in ("storage", "favorite", "dispatched")),
    )
    add("去重后实例", lambda s: s["instances"])
    add("原清单重复行", lambda s: s["extra_listing_rows"])
    add("多实例物种", lambda s: s["duplicate_species"])
    add("当前部件", lambda s: "、".join(x or "未知" for x in s["outfit"]))
    add("当前称号 ID", lambda s: s["title"])
    add("持有 SeerJAX 配置子集物种 / 19", lambda s: len(s["configured_species"]))
    add("配置子集缺少物种", lambda s: "、".join(s["absent_configured"]) or "无")
    add(
        "满级且配招和魂印匹配 / 含槽序也匹配",
        lambda s: f"{len(s['loadout_and_soul'])} / {len(s['ordered_and_soul'])}",
    )
    add("详情 / 总数", lambda s: f"{s['counts']['builds']} / {s['instances']}")
    add("等级 100 / 个体 31", lambda s: f"{s['counts']['level100']} / {s['counts']['dv31']}")
    add("第五槽非空 / 非空技能槽", lambda s: f"{s['counts']['fifth']} / {s['skill_slots']}")
    add("当前 PP 为零的非空槽", lambda s: s["counts"]["zero_pp"])
    add("刻印条目 / 带宝石", lambda s: f"{s['total_marks']} / {s['marks_with_gems']}")
    add(
        "已关联刻印槽 / 未关联",
        lambda s: (
            f"{s['counts'].get('linked_mark_slots', 0)} / {s['counts'].get('unlinked_mark_slots', 0)}"
        ),
    )
    add("未关联中有唯一同宠同 ID 候选", lambda s: s["counts"].get("single_legacy_candidate", 0))
    add(
        "含魂印候选的实例 / 严格匹配实例",
        lambda s: f"{s['counts'].get('with_status5', 0)} / {s['counts'].get('with_exact_soul', 0)}",
    )
    lines += [
        "",
        "位置以独立位置表和两背包为准。普通清单和精英清单有重叠，派遣单列。物种按服务端 ID 计数，同种多只逐只保留。",
        "配置子集逐实例核对。前四槽可换序，第五槽单独比较。同一只还须严格匹配目标魂印。逐项结果见各号 configured.csv，未据此推断刻印、属性面板或实战行为一致。",
    ]
    for s in (a, b):
        label = s["alias"]
        verified = s["comparisons"] and all(v is True for c in s["comparisons"] for v in c.values())
        stable = "一致" if verified and s["closed"] else "未完全确认"
        saved = s["current_team_checks"]
        matches = "一致" if saved and all(saved.values()) else "待核"
        lines += [
            "",
            (
                f"- {label} 从 {s['segments'][0]['start']} 至 {s['segments'][-1]['end']}，"
                f"共 {len(s['segments'])} 段，读前读后索引及装配{stable}。"
                f"已逐只核对背包 {s['bag_details_checked']} 只，在用阵容顺序、部件、称号{matches}。"
            ),
        ]
        if not s["closed"]:
            lines += [
                f"  该号仍为局部快照，缺 {s['instances'] - s['counts']['builds']} 只配置。以下独有数仅适用于已读范围。"
            ]
    for scope, title in (
        ("all", "实际覆盖与图鉴上限"),
        ("max_level", "满级实例的实装覆盖"),
        ("active", "当前出战背包"),
    ):
        lines += [
            "",
            f"## {title}",
            "",
            f"| 去重口径 | {left} | {right} | 共有 | 仅 {left} | 仅 {right} | 并集 |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
        for key, label in SCOPES.items():
            if scope != "all" and key not in ("skills", "effects", "variants", "exact_souls"):
                continue
            values = summary["coverage"][scope][key]
            lines.append(f"| {label} | " + " | ".join(map(str, values.values())) + " |")
    lines += [
        "",
        "## 映射缺口",
        "",
        "以下技能按非零 ID 去重，括号内为受影响的装备槽数，分类可能重叠。未列入限制表的技能仍需实测。",
        "",
        f"| 项目 | {left} | {right} |",
        "|---|---:|---:|",
    ]
    for k, name in [
        ("missing_id", "公共库无 ID"),
        ("stone", "其中符合技能石编码"),
        ("unsupported", "非标准技能记录"),
        ("bad_width", "参数宽度冲突"),
        ("lab_limited", "Fight Lab 曾列限制"),
    ]:
        add(
            name,
            lambda s, k=k: f"{s['skill_issues'][k]['skills']}（{s['skill_issues'][k]['slots']}）",
        )
    add(
        "严格匹配魂印中的支持 / 建模 / 未分类",
        lambda s: " / ".join(
            str(s["soul_rules_exact"].get(k, 0)) for k in ("supported", "model", "unclassified")
        ),
    )
    add("缺参考参数的魂印记录", lambda s: s["counts"].get("soul_arguments_unknown", 0))
    add(
        "其他待解效果记录",
        lambda s: sum(
            s["counts"].get("soul_" + k, 0) for k in ("arguments_differ", "no_binding", "ambiguous")
        ),
    )
    lines += [
        "",
        "- 效果 ID 含可读但参数宽度冲突的记录。参数组合按效果 ID 与有序参数去重，整条技能有宽度冲突即排除。技能内效果顺序保存在 skills.csv。",
        "- 魂印严格口径要求物种、效果号和补齐八位后的参数唯一匹配。缺参考参数的唯一编号另计。支持、建模与未分类均为规则库标签。",
        "- 每只精灵只读一次独立详情。背包、两类仓库、位置、刻印、装扮、称号与预设阵容做前后核对。清单一致无法排除采集期间个别仓库精灵有改动。",
        "- 图鉴列只表示所持物种的公开选项。未装备技能是否解锁、官方客户端版本、实战规则修正和界面读数仍未知。药品只查询体力与活力相关的十个 ID，空响应保留为空。",
        "",
        "## 双向候选",
        "",
        "仅筛选满级、满血、无刻印、无附加效果和抗性读数为零的实例。双方使用单效果属性技，触发方的 PvP 速度至少高出 25。优先展示规则存在缺口及另一号未观察到的组合。每个效果参数组合仅保留一例。",
        "",
        "每组固定双方实例和装配。甲案首回合触发、第二回合对照，乙案交换顺序。对方两轮动作相同。核实两端规则、队伍合法性、套装和实际先手后才能试验。草案均未执行。",
        "",
    ]
    for label, result in cases.items():
        lines += [
            f"### {label} 发起",
            "",
            f"通过筛选 {result['pairs_screened_in']} 组不同实例对位，按效果和参数保留 {len(result['candidates'])} 个对照方案。",
            "",
        ]
        for i, c in enumerate(result["candidates"], 1):
            flags = [
                desc
                for key, desc in (
                    ("exclusive_species", "独有物种"),
                    ("exclusive_variant", "独有参数组合"),
                    ("limitations", "规则受限"),
                    ("needs_lineup", "需换阵"),
                )
                if c[key]
            ]
            lines += [
                (
                    f"{i}. **{c['attacker_name']} → {c['target_name']}**（{c['attacker']} / {c['target']}，速度差 {c['speed_gap']}）。"
                    f"该效果参数组合有 {c['eligible_attackers']} 只符合条件的触发方，覆盖 {c['eligible_pairs']} 组对位。"
                    f"{'、'.join(flags)}。以「{c['trigger_name']}」和「{c['control_name']}」交换轮次，对方两轮用「{c['steady_name']}」。"
                    f"{c['expected']} [甲案]({c['plans'][0]}) · [乙案]({c['plans'][1]})"
                )
            ]
        lines.append("")
    lines += [
        "## 文件索引",
        "",
        "- 按账号查看 pets.csv 与 pets.jsonl。后者含五槽 PP、学习力、PvP 面板、抗性、效果、皮肤与来源。marks.csv 关联刻印和宝石。profile.json 保存阵容、称号、装扮与药品。",
        "- coverage.csv 包含全量、满级、出战和双背包四种范围。species.csv、skills.csv、effects.csv、variants.csv 和 souls.csv 可按两号计数筛选独有项，unresolved-souls.csv 列出非严格匹配。",
        "- summary.json 记录来源摘要和检查结果。cases.json 与 drafts/ 仅用于离线预审。",
        "",
    ]
    return "\n".join(lines)


def audit(paths, out):
    from .resource_cases import draft, screen

    rules = Rules()
    states = [inventory.load(group) for group in paths]
    check(
        len(states) == 2 and states[0]["alias"] != states[1]["alias"], "need two distinct aliases"
    )
    sides = [analyze(s, rules) for s in states]
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "drafts").mkdir(mode=0o700)
    cases = {}
    for i, (state, side) in enumerate(zip(states, sides, strict=True)):
        export_account(out, state, side, rules)
        label = state["alias"]
        other = sides[1 - i]
        result = screen(side, other, rules)
        cases[label] = result
        for j, case in enumerate(result["candidates"], 1):
            for turn in (1, 2):
                file = f"drafts/{label}-{j:02d}-T{turn}.json"
                write(out / file, draft(case, (side, other), turn == 2))
                case["plans"].append(file)
    export_shared(out, sides, rules)
    summary = {
        "schema": "seertrace.resources/v1",
        "references": rules.sources,
        "accounts": [s["summary"] for s in sides],
        "coverage": comparisons(*sides),
    }
    write(out / "cases.json", cases)
    write(out / "summary.json", summary)
    (out / "audit.md").write_text(markdown(summary, cases), encoding="utf-8")
    write(
        out / "digests.json",
        {str(p.relative_to(out)): digest(p.read_bytes()) for p in out.rglob("*") if p.is_file()},
    )
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--account",
        type=Path,
        action="append",
        nargs="+",
        required=True,
        help="repeat twice, each account's segments in order",
    )
    args = cli.parse_args()
    os.umask(0o077)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    out = Path.home() / "workspace/runs/seer-trace" / (stamp + "_resources")
    result = audit(args.account, out)
    print(out)
    return int(
        not all(
            s["closed"]
            and s["count_matches"]
            and all(v is True for check in s["comparisons"] for v in check.values())
            for s in result["accounts"]
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
