# Evidence audit · 2026-12-29

## Local dependencies

The offline CLI and synthetic examples run directly from this checkout. The reference trees in this audit are optional and are excluded from Git. Keep reviewed third-party checkouts outside the project. For commands that require them, use local symlinks at the following paths relative to the repository root.

| Local path | Used for |
| --- | --- |
| `refs/PySeer-main` | Online sessions and inventory parsing. Use the [reviewed PySeer revision](https://github.com/ubreakifix0925/PySeer/tree/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e) and run SeerTrace from the project root. |
| `refs/Suffocat-main` | Static tables for inventory analysis. |
| `refs/seer-fight-lab-master(1)/seer-fight-lab-master` | Inventory rule coverage and optional Node.js 24 simulations. |
| `refs/AstraSeer-main` | Optional transcript checks below. |
| `../seer-jax` | Optional sibling reader and study tools. |

For example, with a reviewed PySeer checkout available at `$HOME/workspace/deps/PySeer`, run the following in a fresh clone.

```bash
mkdir -p refs
ln -s "$HOME/workspace/deps/PySeer" refs/PySeer-main
```

The [inventory audit](resources.md) also needs the public data snapshots pinned in [resource_rules.py](../seertrace/resource_rules.py). Private studies depend on additional inputs that are kept off GitHub. The paths under Sequ and DeepSee-R below identify source material inspected during development.

## What was inspected

All six unpacked repositories under `refs/` were compared byte for byte with the non-directory entries in their supplied ZIP archives. The 7,679 files matched, with no extras in the trees. The revision labels below are ZIP comments, without independent upstream authentication. The Fight Lab ZIP has one extra parent directory after extraction. The initial audit inspected the references read-only and started no reference backend, installer, assistant, client protocol, model or simulator. A subsequent [offline rehearsal](probes.md) ran the pinned Fight Lab simulator on selected scripts.

| Reference | ZIP revision label | Files | License file observed |
| --- | --- | ---: | --- |
| PySeer | `be7e736b478a1c1d1afc60b0d45ce71e4defcf3e` | 37 | No root license found |
| Suffocat | `eeffb76f62aa83d8da39b07248d74beb5e1c3a32` | 124 | No root license found |
| Sequ | `84316f7f1efe86016076a6f71b0d17cc6b4cb304` | 47 | GPL-3.0 |
| DeepSee-R | `506749fd23a7d5f425b01c82121bbfb3a06aa192` | 6,445 | Apache-2.0, also see NOTICE |
| AstraSeer | `7a6ce6b18c7f33d6cb22cbc375ffe224321ca97e` | 513 | Project-specific noncommercial terms |
| Seer Fight Lab | `8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3` | 513 | AGPL-3.0 |

SeerTrace implements independent offline readers. These projects are useful for field hypotheses and empirical test inputs. Do not assume permission to redistribute their code, data or client assets. Keep the [AstraSeer terms](https://github.com/Yozakur4/AstraSeer/blob/7a6ce6b18c7f33d6cb22cbc375ffe224321ca97e/LICENSE) with the provenance of its noncommercial research materials.

### PySeer

[Battle API](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/docs/PySeer.md), [Battle implementation](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/app/PySeer.py), [fight parser](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/app/seer/fightinfo.py), [web backend](https://github.com/ubreakifix0925/PySeer/blob/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e/app/webui.py).

The Python interface offers a decision callback, version-based waits, current teams, active creatures, PP, last skill, abbreviated reports, skills, items and different waits for voluntary switching and death. `_capture_battle` and `_flush_battle_pkts` describe sensitive local live-session logs. A poll of the latest state can skip intermediate events. The client requires an authenticated backend and an entry trigger. Neither room coordination nor supported private headless play is demonstrated. The attack field order is useful. Its shorter tail and optional second block are unsafe assumptions for the native samples.

### Suffocat

README (`README.md`), studio execution (`internal/web/studio/engine.go`), battle loop (`internal/lua/fight/ready.go`), script driver (`internal/lua/fight/fightscript/driver.go`), schema (`internal/protocol/schema/fight.go`), stage mapping (`internal/lua/fight/fighter.go`).

Go selects separate Unity and Flash connections. Lua and YAML scripts can condition actions on the current round, active pet and per-pet counters, with a distinct death callback. Defaults may skip, retreat or use a skill. The battle loop may recompute gain from HP and damage. Treat that as derived data. The full roster branch, change fields, stage index order and sign structure guide the native reader. Script support and command dictionary entries do not establish an official Unity automation interface, invitation handshake, two-seat synchronization or a historical downloader.

### Sequ

Route (`src/api/routes.ts`), history controller (`src/api/controllers/history.controller.ts`), command vocabulary (`src/game/packet/Command.json`). The executable route list includes `GET /api/peak/history` although the README's endpoint examples omit it. The controller requests history for the service session and returns `data.recordList` with a 50-byte video name field, mode, total turns, finish value, identities, winner, ranks/scores, titles, parts and four pick/ban lists. It has no explicit paging in this handler. No verified mapping from video name to an authorized replay download or a local stem was found.

The offline `sequ` adapter reads a successful saved response. It keeps source positions, opaque name hashes, within-response multiplicities, raw mode, turn count, raw finish value and available integer pick/ban arrays. Blank names stay unknown. It excludes identities and does not merge duplicates or guess timestamp units. Zero actual Sequ responses were available. Error, empty-list and collision behavior were tested on invented JSON.

### DeepSee-R

[README](https://github.com/twangrbag/DeepSee-R/blob/506749fd23a7d5f425b01c82121bbfb3a06aa192/README.md), [assistant boundary](https://github.com/twangrbag/DeepSee-R/blob/506749fd23a7d5f425b01c82121bbfb3a06aa192/assistant/README.md), [clean exporter](https://github.com/twangrbag/DeepSee-R/blob/506749fd23a7d5f425b01c82121bbfb3a06aa192/assistant/app/export.py), [journal](https://github.com/twangrbag/DeepSee-R/blob/506749fd23a7d5f425b01c82121bbfb3a06aa192/assistant/engine/journal.py), [asset audit](https://github.com/twangrbag/DeepSee-R/blob/506749fd23a7d5f425b01c82121bbfb3a06aa192/ASSET_AUDIT.md).

The published Windows assistant describes local recording and a sanitized ZIP export. The recorder's C# source and real logs are absent here. Export format 1 includes cumulative `snapshots.jsonl`, optional final `对局/<n>/battle_<n>.json` and other streams. Export can change battle IDs and times, drop fields or lines, and keep only recent games. Advice, estimates, predicted state and simulation events have different provenance from recorder readings. The exporter's structural field widths and counts were particularly useful in testing the Unity files.

The `deepsee` reader supports only a supplied cleaned final JSON object with a battle ID and turns. It keeps click, nonexecution, replacement, action, selected result values, public PP, stage/status snapshots and known outcomes distinct. It retains original list order without asserting initiative. A side-less local click uses the recorder's player perspective. Unsupported choices fail. Snapshots, ZIP archives, advisor journals and arbitrary simulator JSON are outside this contract. Only synthetic contract tests have run on this path.

### AstraSeer

[Visible reports](https://github.com/Yozakur4/AstraSeer/blob/7a6ce6b18c7f33d6cb22cbc375ffe224321ca97e/docs/VISIBLE_REPORTS.md), [report implementation](https://github.com/Yozakur4/AstraSeer/blob/7a6ce6b18c7f33d6cb22cbc375ffe224321ca97e/liveboard/battle_report/stream.py), [preview fields](https://github.com/Yozakur4/AstraSeer/blob/7a6ce6b18c7f33d6cb22cbc375ffe224321ca97e/replays/复现与字段.md), [field study](https://github.com/Yozakur4/AstraSeer/blob/7a6ce6b18c7f33d6cb22cbc375ffe224321ca97e/replays/field/README.md).

The report code distinguishes visible readings and candidates, combines repeated HUD/text observations, and tracks event updates. Equal numbers can be different hits, and same-frame input cannot establish execution order. The supplied video transcriptions are useful for ingestion and timing research. The demo OCR material is a fixture. We did not independently watch the original videos.

### Seer Fight Lab and SeerJAX

[Fight Lab README](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/README.md), [simulator records](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/simulator/records.mjs), [capture normalization](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/rl/capture/normalize.mjs), [observed engine](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/rl/capture/observed-replay.mjs), [live audit](https://github.com/delightedMaster/seer-fight-lab/blob/8b8b9b43446cecbf4f7f30568ac2ca657e1c08c3/simulator/audit-live.mjs).

A simulator record contains versioned rules, initialization and actions for engine replay. A different path consumes live snapshots or offline battle JSON and hydrates state. Fallback stats, estimated challenger, inferred choices and synchronization can obscure errors. Compare before synchronization. The capture producer and original 363 matches behind the 13,603-turn baseline are absent. Aggregate parity and mismatch lists cannot reconstruct those turns.

SeerJAX SPEC (`SPEC.md`), calibration notes (`docs/calibration.md`), M4d (`TASKS.md`) and reader (`seerjax/replay.py`) require versioned observations, separate action and later readings, missingness, hidden randomness and whole-match splits. Fight Lab at the pinned revision is the code-parity target. Empirical calibration is an independent test. The reader is a loss-checking bridge. No real-roster simulator rollout was attempted.

## Reproduce the independent transcript checks

Use a fresh output directory for each run. These commands need the supplied reference files. The last command additionally needs the sibling reader.

```bash
umask 077
p=refs/AstraSeer-main/replays
vault="$HOME/workspace/data/seer-trace/objects"
out="$HOME/workspace/runs/seer-trace/$(date +%F_%H%M%S)_transcripts"
mkdir -p "$out"
python3 -B -m seertrace ingest astra-field "$p/field/alpha_opening.json" "$p/逐回合实战.json" \
  --archive "$vault" > "$out/segment.jsonl"
python3 -B -m seertrace ingest astra-previews "$p/turns.jsonl" "$p/holdout/turns.jsonl" \
  --archive "$vault" > "$out/previews.jsonl"
python3 -B -m seertrace verify "$out/previews.jsonl" --archive "$vault"
python3 -B -m seertrace field-hp "$out/segment.jsonl" --limit 3000
python3 -B -m seertrace project "$out/segment.jsonl" > "$out/observed.json"
python3 -B ../seer-jax/seerjax/replay.py "$out/observed.json"
```

The two field files share one match. Check the video identity, participants and overlapping selection readings before joining turns 1–5 and 6–8. The result has 16 ordered banners. In turn 4 the on-hit reading is 653 after a reported 204, then 957 at next selection. A deliberately altered prediction of 654 produced one directional difference at `turns[4].actions[0].target_hp`. Turn 8 includes a reported zero. These results test the data exchange.

Use only the three opposing impact windows (100.0→52.7, 100.0→87.2, 87.2→48.7 percent and amounts 520, 141, 423). For each cap and display rule, intersect possible integer starting HP with possible ending HP shifted up by the reported loss. The shared feasible caps in 1–3,000 are {1099, 1100} for nearest-tenth half-up rounding and none for truncation. This reproduces a conditional result from the same upstream study. It assumes fixed cap, no change of target, exact red loss within each window, and one display rule. No hidden HP is filled into the trace. The interval calculation was tested against explicit integer enumeration.

The two preview batches contained 110 groups and 3,519 positions. They preserve 65 fit, 26 holdout and 19 external groups. There were 1,979 paired bar readings, 62 explicit gaps, 63 state conflicts and 271 banner candidates. Both action fields were null throughout. No candidate was promoted to a confirmed choice. The adapter ignores forward transitions. Use part and time together because part changes can restart the clock.
