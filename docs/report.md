# 中文离线报告

`report` 从已有实验原件复核后生成终端报告。它不会登录、下载回放、启动游戏或运行模拟器，也不读取 `.env`。公开仓库不附带私有数据，单独克隆后无法复现这些实战。缺少必要输入或核验失败时命令返回 2，不用样例补齐。

## 终端查看

在 SeerTrace 根目录用 Python 3.11+ 运行。建议 Windows Terminal 或 VS Code 的深色主题，**104 列 × 34 行**，UTF-8，使用 Cascadia Mono 或 Consolas，中文回退到微软雅黑或思源黑体。报告含左侧留白最多占 96 列。汉字和全角字符按两列计，箭头、中点、线条和方块按一列计。若终端将这些符号显示为两列，可直接使用 PNG。

```bash
python3 -B -m seertrace report overview
python3 -B -m seertrace report battle --group D3 --trial 1
python3 -B -m seertrace report experiment
```

默认仅在交互终端启用颜色，支持 `NO_COLOR`。在视图名后添加 `--color always` 强制输出真彩色，或用 `--color never` 得到纯文本。截图时只截报告内容，避开终端标题、命令和提示符。

单场战报默认取 D3 第 1 局的前 4 回合。可按组、组内局号、起始回合和连续回合数选取其他片段。回合与局号从 1 开始，超过终局的部分自动截断。节选时仍核验整场，底部显示整场最终胜负。

```bash
# 帝皇之戎第二回合红伤为零，布布花从 528 HP 结算到 91 HP
python3 -B -m seertrace report battle --group D1 --trial 1
# 梅赫维特换入自动出招，与判定实验逐局对照
python3 -B -m seertrace report battle --group K3 --trial 2 --start 1 --count 2
```

## 导出发布图

三个视图共用同一套终端、SVG 和 PNG 排版。命令仍向终端输出报告，另外写入指定的新文件。可以只选一种格式。已有同名文件时换一个文件名。

```bash
out="$HOME/workspace/artifacts/exports/seer-trace"
mkdir -p "$out"
dest=$(mktemp -d "$out/reports-XXXXXXXX")
for view in overview battle experiment; do
    python3 -B -m seertrace report "$view" \
        --svg "$dest/$view.svg" --png "$dest/$view.png"
done
printf '%s\n' "$dest"
```

- SVG 使用 Python 标准库生成，不引用外部图片、脚本或网络字体。查看端需要中文字体。
- PNG 在 Linux 或 WSL 上调用本地 `fc-list` 和支持 SVG 的 `gdk-pixbuf-thumbnailer`，长边 2400 像素。找不到中文字体时尝试 WSL 默认挂载的 Windows 字体目录。可通过环境变量 `SEERTRACE_FONT_DIR` 指定本机字体目录。栅格化只接收报告的 SVG。
- 导出的内容只展示甲乙方、图鉴名、数值和结论。即使不显示编号、昵称、时间、路径和摘要，玩家仍有可能靠阵容和对战细节认出个别对局。只分享有权公开的内容，原件和私有表格留在本机。

## 原件与口径

默认工作区为 `~/workspace`，可在各视图后传入 `--workspace DIR`。默认在 `runs/seer-trace/` 下按目录名选最新的带 `summary.json` 的对应批次。需要固定快照时，概览用 `--library DIR`，战报和判定用 `--evidence DIR`，参数均指向目录。三个视图均校验 `data/seer-jax/` 中与[资源审计](resources.md)相同版本的本地公开表。物种名取自 `effects/` 指向的 `catalog/`，技能名取自 `public-rules/`。

### 回放采集

读取 [多账号合并库](history.md#多账号合并和去重)（`*_library`），从 `data/seer-trace/manifests` 和 `objects` 重建列表与轨迹。重复记录数是核验通过的来源行数减去独立对局数。分片按每场的原始回放引用计，排除本地索引。换宠按换入事件计，包括补位和终局前的换人。

示例按对局长度排序，等间隔选取最多五场。已有 SeerJAX 划分中的预留局只计入采集总数。甲乙沿用回放阵容顺序，胜负来自战绩。结束标记用于核对，不能单独推断胜负。本次 40 场均有结束标记，37 场胜者一致，另 3 场未确认。

### 单场战报

读取 [私房合并证据](duel-followup.md#离线复算)（`*_duel_evidence`）。逐场核对计划摘要、开场队伍、双方日志、两份战绩、回放分片与终局，再从日志复算每回合并与合并记录对照。首批 P0/P1 还需要原始 `*_duel_review`。甲乙是固定实验角色，房主互换不改变角色。

- 提交操作来自实际发送记录。服务端回执确认收到了选招。结算技能来自双方结算记录，技能出现不保证命中。技能号为零时显示“未见技能”，有技能号但攻击次数为零时另行标注。
- PP 优先取结算技能，未见技能时取提交的招式。HP 从开场、入场或上一回合结算读数算起。上限为零时不报结算 HP。问号是缺测，横线是该项不适用。血条按本回合结算上限分成八格，以数字为准。
- 红伤取技能记录的 `hurt`，不等同于屏幕飘字或净扣血。异常按结算时已确认的客户端映射显示，不能从状态共现推断因果。D3 第 1 局前两回合是指定观察期，后两回合为收尾。战报覆盖全局。

### 自动判定实验

[梅赫维特换入](duel-batch.md#梅赫维特换入)使用 K3、K4 各 4 局，另列 K0 首发手选 4 局。先核对同一个体、面板、技能顺序、梅赫维特魂印 2038、柯尔霍德魂印 2150、两种建房方向和首回合提交。只有换入组计入第一格选招的分母。该格技能出现在结算且攻击次数为正时计为符合。双端和回放各自核对，每局只计一次。

可选比对使用 `data/seer-jax/*_seertrace-sysid-*/manifest.json` 关联相同合并证据，再读取 `runs/seer-jax/*_sysid-*/archive` 的已保存结果，可用 `--reference DIR` 指定。检查文件摘要及实测值，只列原版 Fight Lab 的首回合预测。每个配置的 8 个种子与两种挑战方向共用 16 条模拟，不能按实服局数倍增。找不到匹配的交接包或对照时，默认仅显示实服部分。显式指定了不匹配的目录则报错。

## 回归测试

本机保留 2026-12-29 的 40 场历史库、118 局私房与对应模拟结果时，可运行下列检查。测试覆盖导出脱敏、缺测、节选、全部私房的原件核对和不完整实验拒绝。省略工作区变量时仅运行不依赖私有材料的测试。

```bash
TMPDIR="$HOME/workspace/scratch" SEERTRACE_REPORT_WORKSPACE="$HOME/workspace" \
    python3 -B -m unittest discover -s tests -p test_report.py -v
```
