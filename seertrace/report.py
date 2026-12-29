"""Screenshot-friendly Chinese views of previously collected evidence."""

import os
import sys
from pathlib import Path

from .duel_evidence import STATUSES
from .model import SIDES, STATS
from .report_data import Duels, Names, history_sample, latest
from .report_screen import Screen, png
from .storage import check

SIDE = {"player": "甲", "enemy": "乙"}
COLOR = {"player": "teal", "enemy": "blue"}
STATUS = {i: name for i, name, _ in STATUSES}


def _result(winner):
    return SIDE[winner] + "方胜" if winner else "胜负未定"


def overview(names, stats, counts, sample):
    page = Screen("回放采集", "国服历史战绩")
    page.row((0, "多账号回放库", "text"), kind="title")
    scope = (
        f"{len(stats['accounts'])} 个授权账号   /   {stats['queries']} 次自动采集"
        "   /   无需打开游戏窗口，仅含当时能查到的战绩"
    )
    page.row((0, scope, "soft"))
    page.gap()
    total = stats["unique_matches"]
    metrics = [
        (0, stats["verified_rows"], "核验通过的记录", "text"),
        (25, stats["verified_rows"] - total, "合并的重复记录", "orange"),
        (50, total, "去重后的对局", "teal"),
        (74, stats["unique_turns"], "解析回合数", "blue"),
    ]
    page.row(*[(x, f"{n:,}", c) for x, n, _, c in metrics], kind="number")
    page.row(*[(x, label, "soft") for x, _, label, _ in metrics])
    page.gap()
    page.row((0, "对局选摘", "teal"), (16, "按回合数从短到长排列", "soft"), kind="heading")
    columns = (0, 27, 56, 68, 82)
    page.row(
        *[
            (x, s, "soft")
            for x, s in zip(columns, ("甲方首发", "乙方首发", "回合", "换宠次数", "战绩结果"))
        ],
        kind="note",
    )
    for m in sample:
        page.row(
            (0, names.pet(m.leads[0]), "teal"),
            (27, names.pet(m.leads[1]), "blue"),
            (56, str(m.rounds).rjust(3), "text"),
            (68, str(m.changes).rjust(4), "text"),
            (82, _result(m.winner), COLOR.get(m.winner, "orange")),
        )
    if not sample:
        page.row((0, "本批没有可展示的对局", "soft"))
    page.rule()
    page.row(
        (0, "归档复核", "teal"),
        (16, f"排除 {stats['excluded_rows']} 条记录", "soft"),
        kind="heading",
    )
    page.row(
        (0, f"{counts['end']} / {total} 场", "teal"),
        (16, "从原件重建成功，双方阵容、回合数和结束标记均已核对", "text"),
    )
    page.row(
        (0, f"{counts['parts']:,} 片", "blue"),
        (
            16,
            f"回放分片中共识别出 {counts['change']:,} 次换宠、{counts['item_record']:,} 条道具记录",
            "text",
        ),
    )
    confirmed = counts["confirmed"]
    page.row(
        (0, f"{confirmed} 场", "text"),
        (16, "战绩胜者与回放标记一致", "text"),
        (46, f"另有 {total - confirmed} 场胜负未确认", "orange"),
    )
    return page


def _block(t, side):
    (b,) = [row for row in t["blocks"] if row["side"] == side]
    return b


def _value(n):
    return "?" if n is None else str(n)


def _delta(before, after):
    return f"{_value(before)} → {_value(after)}"


def _hp(b):
    return b["hp"] if b["max_hp"] else None


def _reading(names, t, side, lineup):
    b = _block(t, side)
    before = t["before"][side]
    who = names.pet(lineup[side][b["slot"] - 1]["pet_id"])
    choice = t["submitted"][side]
    skill = b["skill_id"]
    notes = []
    if isinstance(choice, int):
        submitted = names.skill(choice)
    elif "slot" in choice:
        submitted = "主动换入"
    else:
        submitted = "使用药剂"
    if t["changes"].get(side, {}).get("reason") == "replacement":
        notes.append(f"{SIDE[side]}方由{who}补位")
    if skill and not b["atk_times"]:
        notes.append(f"{who}有技能记录，攻击次数为 0")
    if b["statuses"]:
        labels = [STATUS.get(v["id"], "未知状态") for v in b["statuses"]]
        notes.append(who + "结算时有" + "、".join(dict.fromkeys(labels)))
    move = skill or (choice if isinstance(choice, int) else None)
    pp = "—"
    if move:
        pp = _delta(before.get("pp", {}).get(str(move)), b.get("pp", {}).get(str(move)))
    hp = _hp(b)
    pp_color = "text" if move else "soft"
    if move and not skill and "?" not in pp:
        pp_color = "orange"
    cells = [
        (5, SIDE[side], COLOR[side]),
        (8, who, "text"),
        (25, submitted, "soft"),
        (41, names.skill(skill) if skill else "未见技能", COLOR[side] if skill else "soft"),
        (57, pp, pp_color),
        (67, str(b["hurt"]) if skill else "—", "orange" if skill else "soft"),
        (74, _delta(_hp(before), hp), "text"),
    ]
    if hp is not None:
        filled = 8 if hp == b["max_hp"] else min(7, max(int(hp > 0), round(8 * hp / b["max_hp"])))
        cells.append((86, "█" * filled + "░" * (8 - filled), COLOR[side]))
    return cells, notes


def _headline(names, game, turns):
    # A zero skill ID is not an explanation. Only mention what the two PP readings show.
    for t in turns:
        for side in SIDES:
            b = _block(t, side)
            choice = t["submitted"][side]
            if not isinstance(choice, int) or b["skill_id"]:
                continue
            pp = b.get("pp", {}).get(str(choice))
            if pp is not None and t["before"][side].get("pp", {}).get(str(choice)) == pp:
                pet = names.pet(game.lineup[side][b["slot"] - 1]["pet_id"])
                return f"第 {t['turn']} 回合，{pet}选了{names.skill(choice)}，PP 仍是 {pp}"
    a, b = (names.pet(game.lineup[s][0]["pet_id"]) for s in SIDES)
    return f"{a} 对阵 {b}"


def battle(names, game, start=1, count=4):
    total = len(game.turns)
    check(1 <= start <= total and count >= 1, "invalid round window")
    end = min(total, start + count - 1)
    scope = f"全场 {total} 回合"
    if start != 1 or end != total:
        scope = f"节选第 {start}–{end} 回合，共 {total} 回合"
    page = Screen("单场战报", "双账号私房")
    teams = game.lineup
    window = game.turns[start - 1 : end]
    page.row((0, _headline(names, game, window), "text"), kind="title")
    for s in SIDES:
        starter, bench = teams[s]
        page.row(
            (0, SIDE[s] + "方", COLOR[s]),
            (7, "首发", "soft"),
            (13, names.pet(starter["pet_id"]), "text"),
            (31, f"{starter['hp']} HP", "soft"),
            (46, "后备", "soft"),
            (52, names.pet(bench["pet_id"]), "text"),
            (70, f"{bench['hp']} HP", "soft"),
        )
    page.gap()
    page.row((0, scope, "teal"), (46, "按甲乙排列，与出手先后无关", "soft"), kind="heading")
    headers = (
        (0, "回合"),
        (8, "在场精灵"),
        (25, "提交操作"),
        (41, "结算技能"),
        (57, "本招 PP"),
        (67, "红伤"),
        (74, "HP 变化"),
        (86, "余量"),
    )
    page.row(*[(x, label, "soft") for x, label in headers], kind="note")
    for t in window:
        if t["turn"] > start:
            page.gap()
        notes = []
        for s in SIDES:
            cells, details = _reading(names, t, s, teams)
            prefix = [(0, f"{t['turn']:02}", "text")] if s == "player" else []
            page.row(*prefix, *cells)
            notes.extend(details)
        for detail in notes:
            page.row((8, detail, "orange"), kind="note")
    page.rule()
    page.row(
        (0, f"终局   {_result(game.winner)}", COLOR.get(game.winner, "orange")),
        (24, f"双方日志与回放一致   /   {total} 回合   /   {game.parts} 个分片", "text"),
        kind="focus",
    )
    page.row((0, "“未见技能”表示结算未标出招式，原因未知。问号表示读数缺失。", "soft"), kind="note")
    page.row((0, "换宠回合从入场 HP 算起。红伤与整回合的净损血量可能不同。", "soft"), kind="note")
    return page


def _common(values, mixed="各局不同"):
    values = set(values)
    return values.pop() if len(values) == 1 else mixed


def _moves(names, games, side):
    def label(block):
        if not block["skill_id"]:
            return "未见技能"
        if not block["atk_times"]:
            return "次数为零"
        return names.skill(block["skill_id"])

    return _common(label(_block(g.turns[0], side)) for g in games)


def _pp(games):
    def reading(game):
        t = game.turns[0]
        b = _block(t, "player")
        key = str(b["skill_id"])
        return _delta(t["before"]["player"]["pp"].get(key), b.get("pp", {}).get(key))

    return _common(map(reading, games))


def _comparison(page, games, reference):
    fields, count = reference

    def values(group, keys):
        live, model = [], []
        for game in games[group]:
            b = _block(game.turns[0], "player")
            for k in keys:
                r = fields[group, game.trial, "player." + k]
                field, key = k.split("_", 1)
                observed = b["pp" if field == "pp" else "stages"][key]
                support = r["support"]
                check(
                    r["observed"] == observed
                    and not r["missing"]
                    and all(
                        type(v) is int and -6 <= v <= 99 and type(n) is int and n > 0
                        for v, n in support
                    )
                    and sum(n for _, n in support) == count > 0,
                    "unmatched simulation field",
                )
                live.append(observed)
                model.extend(value for value, _ in support)
        return _common(live), _common(model, "多种结果")

    pp = values("K3", ["pp_29215"])
    stages = values("K4", ["stage_" + key for key in STATS])
    page.rule()
    page.row(
        (0, "实服与模拟器", "blue"),
        (26, f"Fight Lab 原版，沿用每种配置的 {count} 次模拟记录", "soft"),
        kind="heading",
    )
    page.row(
        (0, "换入回合结束时", "soft"), (44, "实服", "soft"), (65, "Fight Lab", "soft"), kind="note"
    )
    for label, (observed, predicted), fmt in (
        ("灼目天星剩余 PP", pp, "{}"),
        ("七重沙海的六项能力等级", stages, "各 {:+d}"),
    ):
        page.row(
            (0, label, "text"),
            (44, fmt.format(observed) if type(observed) is int else observed, "teal"),
            (65, fmt.format(predicted) if type(predicted) is int else predicted, "orange"),
        )


def experiment(names, games, reference):
    a, b, manual = (games[g] for g in ("K3", "K4", "K0"))
    swaps = a + b
    lineup = a[0].lineup
    lead, pet = lineup["player"]
    foe = lineup["enemy"][0]
    page = Screen("自动判定实验", "双账号私房")
    page.row((0, f"只换宠，{names.pet(pet['pet_id'])}会自动用哪一招？", "text"), kind="title")
    page.row(
        (0, "甲方", "teal"),
        (7, f"{names.pet(lead['pet_id'])} → {names.pet(pet['pet_id'])}", "text"),
        (32, f"{pet['hp']} HP   /   速度 {pet['stats']['spd']}", "soft"),
        (62, "只提交换宠", "teal"),
    )
    page.row(
        (0, "乙方", "blue"),
        (7, f"{names.pet(foe['pet_id'])}首发", "text"),
        (32, f"{foe['hp']} HP   /   速度 {foe['stats']['spd']}", "soft"),
        (62, f"每局都选{names.skill(29465)}", "blue"),
    )
    page.gap()
    page.row(
        (0, "换入对照", "teal"),
        (16, "同一只精灵，只对调前两招的位置。两边轮流建房。", "soft"),
        kind="heading",
    )
    headers = (
        (0, "第一格"),
        (15, "第二格"),
        (30, "换入时出招"),
        (48, "本招 PP"),
        (63, "乙方结算技能"),
        (83, "局数"),
    )
    page.row(*[(x, h, "soft") for x, h in headers], kind="note")
    matched = 0
    for group in (a, b):
        first, second = group[0].lineup["player"][1]["skills"][:2]
        matched += sum(
            block["skill_id"] == first and block["atk_times"] > 0
            for block in (_block(game.turns[0], "player") for game in group)
        )
        page.row(
            (0, names.skill(first), "teal"),
            (15, names.skill(second), "soft"),
            (30, _moves(names, group, "player"), "teal"),
            (48, _pp(group), "orange"),
            (63, _moves(names, group, "enemy"), "blue"),
            (83, f"{len(group)} 局", "text"),
        )
    page.gap()
    page.row(
        (0, f"{matched} / {len(swaps)} 局", "teal"),
        (16, "换入时自动用了第一格技能，甲方没有另选技能。", "text"),
        kind="focus",
    )
    page.gap()
    page.row(
        (0, "手选对照", "blue"),
        (16, f"另 {len(manual)} 局，梅赫维特首发选用{names.skill(29215)}", "text"),
        (62, f"PP  {_pp(manual)}", "orange"),
        kind="heading",
    )
    page.row((0, "PP 只显示净变化。即使前后相同，也可能是先扣再回补。", "soft"))
    if reference:
        _comparison(page, games, reference)
    page.gap()
    page.row(
        (0, f"{len(swaps) + len(manual)} 局", "teal"),
        (10, "双方日志与回放一致。只比较首回合，结论限于这套配置。", "soft"),
        kind="note",
    )
    return page


def add_parser(commands):
    parser = commands.add_parser("report", help="中文离线报告与 SVG 导出")
    views = parser.add_subparsers(dest="view", required=True)
    for key, label in (
        ("overview", "历史回放概览"),
        ("battle", "私房单场战报"),
        ("experiment", "梅赫维特换入对照"),
    ):
        view = views.add_parser(key, help=label, description=label + "，只读已有归档。")
        view.add_argument(
            "--workspace", type=Path, default=Path.home() / "workspace", help="工作区根目录"
        )
        view.add_argument(
            "--color", choices=("auto", "always", "never"), default="auto", help="终端颜色"
        )
        view.add_argument("--svg", type=Path, metavar="FILE", help="另存独立 SVG，文件须为新文件")
        view.add_argument(
            "--png", type=Path, metavar="FILE", help="另存 PNG，需本地 GdkPixbuf 和中文字体"
        )
        if key == "overview":
            view.add_argument("--library", type=Path, metavar="DIR", help="指定已合并的回放库")
        else:
            view.add_argument("--evidence", type=Path, metavar="DIR", help="指定私房合并证据目录")
        if key == "battle":
            view.add_argument("--group", default="D3", type=str.upper, help="实验组，默认 D3")
            view.add_argument("--trial", default=1, type=int, help="组内局号，从 1 开始")
            view.add_argument("--start", default=1, type=int, help="起始回合，从 1 开始")
            view.add_argument("--count", default=4, type=int, help="连续回合数，默认 4")
        if key == "experiment":
            view.add_argument("--reference", type=Path, metavar="DIR", help="指定已有模拟对照目录")


def render(args):
    root = args.workspace
    names = Names(root)
    if args.view == "overview":
        path = args.library or latest(root, "library")
        check(path, "no replay library")
        return overview(names, *history_sample(root, path))
    path = args.evidence or latest(root, "duel_evidence")
    check(path, "no merged evidence")
    duels = Duels(root, path)
    if args.view == "battle":
        return battle(names, duels.game(args.group, args.trial), args.start, args.count)
    return experiment(names, duels.entry_study(), duels.reference(args.reference))


def main(args):
    try:
        page = render(args)
    except (OSError, ValueError, KeyError, AttributeError, IndexError, TypeError, StopIteration):
        # Parser errors may contain paths, account aliases, hashes or raw keys.
        print("无法复核报告。请检查本地归档、图鉴、批次和所选局号或回合。", file=sys.stderr)
        return 2
    color = args.color == "always" or (
        args.color == "auto"
        and sys.stdout.isatty()
        and "NO_COLOR" not in os.environ
        and os.environ.get("TERM") != "dumb"
    )
    if args.svg or args.png:
        try:
            svg = page.svg().encode("utf-8")
            outputs = {}
            if args.svg:
                outputs[args.svg] = svg
            if args.png:
                check(args.png != args.svg, "same output")
                outputs[args.png] = png(svg, args.workspace)
            check(not any(path.exists() for path in outputs), "file exists")
            for path, content in outputs.items():
                with path.open("xb") as f:
                    f.write(content)
        except (OSError, ValueError):
            print(
                "导出失败。请使用已有目录下的新文件名。PNG 另需 GdkPixbuf 和中文字体。",
                file=sys.stderr,
            )
            return 2
    print(page.text(color))
    return 0
