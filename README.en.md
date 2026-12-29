# SeerTrace

[简体中文](README.md) · **English**

**Collect Seer battle records, parse replays, and verify experiments.** SeerTrace turns local Unity replays, manual battle reports, and match histories from authorized accounts into JSON Lines and CSV files that retain their sources. Inspect moves, switches, HP, and PP turn by turn, or rebuild a match from the original files to compare a simulator's predictions with what happened in play.

[Installation](#installation) · [Offline example](#offline-example) · [Local replays](#local-replays) · [Account history](#account-history) · [Two-account experiments](#two-account-experiments) · [Troubleshooting](#troubleshooting) · [License](#license)

| Goal | Start here | What you need |
| --- | --- | --- |
| See what a battle trace looks like | [Import and verify a sample](#offline-example) | Python 3.11+ and the included example |
| Analyze downloaded matches | [Find and archive replays](#local-replays) | A local `record` directory or one dated subdirectory |
| Open replays in batches through the client | [Desktop playback](#desktop-playback) | WSL2 and a signed-in Windows client |
| Retrieve history and replays without opening a game window | [Query one account](#account-history) | The pinned PySeer revision and one authorized account |
| Merge batches and remove duplicate matches | [Multi-account replay library](#multi-account-replay-library) | Completed history runs. Offline merging requires no sign-in |
| Design controlled trials and compare both sides | [Two-account experiments](#two-account-experiments) | Plan offline. Online trials require an authorized pair |

## Installation

### Run from source

Use Bash on Linux or WSL2 with Git and Python 3.11 or later. The offline readers use the Python standard library, so you can run them directly from the checkout. If you already have a copy, go to its root directory.

```bash
python3 --version   # Requires Python 3.11 or later
git clone https://github.com/MuX2001/SeerTrace.git "$HOME/workspace/projects/seer-trace"
cd "$HOME/workspace/projects/seer-trace"
python3 -B -m seertrace --help
```

The help output should list `collect`, `ingest`, and `verify`. Run the examples below from the repository root. The `-B` flag keeps Python from writing bytecode into the source tree.

### Optional virtual environment

To use the offline tools from other directories, install the checkout into a virtual environment. If you already have a suitable environment, activate it and skip the creation step. Check that the environment is active before running pip.

```bash
python3 -m venv "$HOME/workspace/envs/venv/seer-trace"
source "$HOME/workspace/envs/venv/seer-trace/bin/activate"
python3 -m pip install .
python3 -B -m seertrace --help
```

Installation may need an internet connection to download build tools. Examples, tests, and optional reference libraries use paths relative to the checkout. Run workflows that use PySeer or Fight Lab from the repository root. See [local dependencies](docs/audit.md#local-dependencies) for the full list.

## Offline example

This example needs no game client, account, or network access. It converts a [fictional battle report](examples/fixture-notes.json) into one trace, archives the input, and rebuilds the trace from that archive. Each run creates a new example directory.

```bash
umask 077
runs="$HOME/workspace/runs/seer-trace"
vault="$HOME/workspace/data/seer-trace/objects"
mkdir -p "$runs"
demo=$(mktemp -d "$runs/notes-demo-XXXXXXXX")

python3 -B -m seertrace ingest notes examples/fixture-notes.json \
    --archive "$vault" > "$demo/trace.jsonl"
python3 -m json.tool "$demo/trace.jsonl"
python3 -B -m seertrace verify "$demo/trace.jsonl" --archive "$vault"
```

The trace has `schema` set to `seertrace.trajectory/v1` and `origin` set to `fixture`. Look under `turns[0].events` to see the intended move (`intent`), the action taken (`action`), and the observed result (`hit`) as separate events. After verification, the summary should show `1` for both `match_keys` and `turn_rows`.

JSON Lines stores one record per line. This example has just one record, so `json.tool` can format the whole file. For a file with multiple matches, use `head -n 1 trajectories.jsonl | python3 -m json.tool` to inspect the first record.

## Local replays

### Find and archive the cache

1. Sign in to the official Windows client with an account you may use. Open **头像 → 对战记录 → 回放** (Profile → Battle history → Replay). Let the replay finish if possible and wait for the files to settle. See the [account FAQ](https://www.taptap.cn/moment/677238891467507739) and [replay announcement](https://www.taptap.cn/moment/733374714159826778).
2. Run the command below in WSL2. SeerTrace uses PowerShell and `wslpath` to find `AppData/LocalLow/taomee/赛尔号/record` under the current Windows user profile. If you already have an authorized copy of the cache, skip to the commands for an explicit directory.
3. Note the returned `output` path. Open `summary.json` and `review.csv` in that directory.

```bash
python3 -B -m seertrace collect
```

On Linux or WSL2, you can supply the path to the `record` directory or a single `YYYY_MM_DD` subdirectory. Replace the example path with yours and keep the original filenames and directory structure.

```bash
record_dir="$HOME/workspace/data/seer-trace/record"
python3 -B -m seertrace discover "$record_dir"    # Inspect groups and parser status
python3 -B -m seertrace collect "$record_dir"     # Archive files and write reports
```

`collect` reads the local cache without modifying it. It archives **every replay group** in the selected directory, including incomplete groups. To import just one match, use the `key` returned by `discover` and follow the [single-group instructions](docs/unity.md#repeatable-commands). You can also set `SEERTRACE_RECORD` to choose a default cache directory.

### Read and verify the results

Each collection gets a directory under `~/workspace/runs/seer-trace/`. SeerTrace stores original files by content hash in `~/workspace/data/seer-trace/objects/` and retains indexes in the adjacent `manifests/` directory. If you chose a different root with `--workspace`, point verification at the same archive.

| File | What to look for |
| --- | --- |
| `summary.json` | `groups_found` counts groups, `turn_rows` counts parsed turns, and `unparsed` lists groups the reader could not parse |
| `cache-index.jsonl` | File hashes and status for each group. `with_marker` has an end marker, `partial` lacks one, and `unparsed` includes a diagnostic |
| `review.csv` | Two rows per turn in the order of the result blocks in the file. Filter by turn, creature, skill, or damage |
| `trajectories.jsonl`, `matches/` | All parsed traces and individual match files, with sources and the evidence behind each event |
| `calibration/` | Compact views for downstream tools such as SeerJAX. The full traces retain the original detail |

Enter the previous `output` path when prompted. Verification rebuilds the saved traces from archived inputs.

```bash
read -r -p 'Full path to the previous collect output directory ' run
vault="$HOME/workspace/data/seer-trace/objects"
python3 -B -m seertrace verify "$run/trajectories.jsonl" --archive "$vault"
```

After playing more replays, compare collections with `python3 -B -m seertrace collect "$record_dir" --since "$run"`. Omit `"$record_dir"` if you used automatic discovery in WSL2. The `changes` report identifies new or modified files and groups that gained an end marker.

Treat a skill ID of zero as unknown. The `hurt` and `real_hurt` fields can differ. See [field interpretation and measured coverage](docs/unity.md).

### Desktop playback

To open replays in batches, sign in to the Windows client and go to **头像 → 对战记录 → 所有** (Profile → Battle history → All). Keep the window in the foreground with a **1600 × 900 client area**. Inspect the screen from WSL2 first, then choose whether to scan or play.

```bash
python3 -B -m seertrace.playback                # Inspect the screen without sending input
python3 -B -m seertrace.playback --scan         # Scroll and count rows
python3 -B -m seertrace.playback --execute      # Open replays in order and archive them
```

Scanning and playback move the system mouse. Supervise the run throughout. Switching windows interrupts it. Automated input can put your account at risk. Read [Taomee's terms](https://www.61.com/about/service.html) and the [desktop playback and recovery guide](docs/playback.md) first.

## Online setup

**Only use accounts and data you have permission to access.** SeerTrace is an unofficial research tool. Signing in may disconnect other sessions on the same account. Game sessions use plain TCP. Replay downloads use unencrypted HTTP, and the URL path contains participant IDs. Use a trusted network and review the [account risks](docs/rooms.md) first. You can skip this section for local parsing.

### Set up PySeer

Online sign-in and inventory parsing require the [pinned PySeer revision](https://github.com/ubreakifix0925/PySeer/tree/be7e736b478a1c1d1afc60b0d45ce71e4defcf3e). Keep the reference library outside this repository and link it from the SeerTrace root. If you already have this revision, set `dep` to that directory and skip the clone.

```bash
dep="$HOME/workspace/deps/PySeer"
git clone https://github.com/ubreakifix0925/PySeer.git "$dep"
git -C "$dep" rev-parse HEAD
```

Check that the output is `be7e736b478a1c1d1afc60b0d45ce71e4defcf3e`. If the upstream branch has moved, use the source at the revision linked above. After checking the revision, create the link unless it already points to the correct directory.

```bash
mkdir -p refs
ln -sT "$dep" refs/PySeer-main
```

SeerTrace checks the hashes of the required files. You do not need to start the PySeer WebUI or supply credentials to another application.

### Configure local accounts

Keep the private configuration on a Linux filesystem. These commands preserve an existing `.env` file. Edit it locally using [`.env.example`](.env.example) as the template.

```bash
test -e .env || install -m 600 .env.example .env
chmod 600 .env
git check-ignore .env
```

- For one account's history, fill in `SEER_ALPHA_ID` and `SEER_ALPHA_PASSWORD`. Remove unused account entries and `SEER_PAIRS`.
- For two-account experiments, fill in both `ALPHA` and `BETA` and keep `SEER_PAIRS=ALPHA:BETA`. The host is on the left and the guest on the right.
- Aliases appear in reports and logs. Avoid real names and account numbers. Never run `source .env`. Keep credentials out of command arguments, screenshots, and Git.

Run these offline checks after saving. The first lists aliases and pairings. The second previews a history query. Neither command signs in.

```bash
python3 -B -m seertrace rooms --list
python3 -B -m seertrace history --account ALPHA
```

## Account history

### Query one account

`history` signs in to the selected account, retrieves the current **所有** (All) list, and closes the game connection. **Both commands below sign in.** Choose one. Only matches on the current list are available through this query. Older matches may be missing.

```bash
python3 -B -m seertrace history --account ALPHA --execute --list-only  # History list only
python3 -B -m seertrace history --account ALPHA --execute              # List and available replays
```

Open `history.csv` for results and lineups, `results.jsonl` for each replay's verification status, and `review.csv` for turn-by-turn readings. You can verify a completed run offline.

```bash
read -r -p 'Full path to the history output directory ' previous_run
python3 -B -m seertrace history --verify "$previous_run"
```

If a download stops early, set `previous_run` to the same account's replay run containing `parts.jsonl`. Run `python3 -B -m seertrace history --account ALPHA --execute --resume "$previous_run"` to sign in again, refresh the list, and reuse saved parts. A list-only run cannot serve as a resume point.

### Multi-account replay library

`library` merges sources for the same match while preserving each account's perspective. Offline merging requires at least one completed replay run per alias.

```bash
python3 -B -m seertrace library ALPHA BETA             # Merge offline
python3 -B -m seertrace library ALPHA BETA --execute   # Refresh each account online, then merge
```

Browse matches in `history.csv` or filter by account in `accounts.csv`. Set `library` to the `output` directory returned by the merge and run `python3 -B -m seertrace library --verify "$library"` to verify it offline. See [merging and deduplication](docs/history.md#多账号合并和去重).

## Two-account experiments

### Plan trials offline

The [sample plan](examples/private-plan.json) defines four controlled matches. Each command prints four JSON lines, one instruction card per match for the selected side. Cards describe planned actions. Record actual choices and outcomes separately.

```bash
python3 -B -m seertrace schedule examples/private-plan.json --side player
python3 -B -m seertrace schedule examples/private-plan.json --side enemy
```

For your own trial, save a copy of the plan outside the repository and fill in the observed lineups and client version. Have each side record its observations independently. Follow the [two-perspective trial guide](docs/trials.md) to import both reports and compare action order with `order-study`.

### Join and hold a room

Start with [one configured pair](#configure-local-accounts). Preview the pairing first, then choose one execution mode. Each pair gets a separate numbered room in traditional free mode. Once both sides confirm they are in the same room, SeerTrace emits `paired` and checks the room every 30 seconds by default. Both accounts stay unready, so the battle does not start.

```bash
python3 -B -m seertrace rooms                                     # Preview offline
python3 -B -m seertrace rooms --pair ALPHA:BETA --duration 360 --execute
python3 -B -m seertrace rooms --all --execute                      # All pairs, Ctrl+C to stop
```

Omitting `--duration` keeps the room open until you stop the command. Check for `released` and `closed` events on exit. See the [room guide](docs/rooms.md) for concurrent pairs, disconnects, and limitations.

### Inventory and battle mechanics

| Workflow | Requirements and effects |
| --- | --- |
| [Two-account inventory audit](docs/resources.md) | Configure one pair and preview with `python3 -B -m seertrace.resources`. Adding `--execute` queries each inventory in turn and saves private snapshots. Offline analysis also requires pinned public data tables |
| [Offline rehearsal](docs/probes.md) | `seertrace.probes` requires an inventory audit and a study handoff. The `--simulate` option also requires Node.js 24 and the pinned Fight Lab revision |
| [Private pilot battles](docs/duel.md) and [follow-up batches](docs/duel-batch.md) | Limited to the original study's authorized pair and designated creatures. Execution can change teams, start battles, or adjust equipment. Item trials consume inventory. Batch tools also require a [private study profile](docs/duel-batch.md#本地授权配置) |

The public repository excludes third-party source trees, personal configuration, original replays, inventory snapshots, and private study files. See [results and remaining gaps](docs/duel-followup.md) for the automated battles. Offline parsing and trial planning work independently.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `No module named seertrace` | Run from the directory containing `pyproject.toml` and `seertrace/` or activate the environment where you installed the package. Check the interpreter with `python3 --version` |
| `no matching cached replays` | Play a replay you may access and check for dated subdirectories with the original `.replay` files. An empty cache cannot list server history |
| `replay changed during read` or `partial` | Wait for writes to finish and collect again. If the end marker is still missing, keep the fragment and leave the outcome unknown |
| `collect` exits with code 1 | Some groups could not be parsed. Check `error` in `cache-index.jsonl`. Reports still cover the groups that parsed successfully |
| `account file is not private` | Store the configuration on a filesystem that supports POSIX permissions and run `chmod 600 .env` |
| `unexpected PySeer revision` | Check the revision behind `refs/PySeer-main` and look for local edits or line-ending conversions |

**Check privacy before sharing.** Raw files may contain both players' IDs, nicknames, and details of individual creatures. Even after removing IDs, timestamps, lineups, and file hashes may identify a match. Keep originals, reports, and logs local. For bug reports, use fictional inputs or a minimal example with identifying details removed.

## Tests and research notes

```bash
python3 -B -m unittest discover -s tests -v
```

Core tests use synthetic data and in-memory services. Tests that depend on reference libraries, SeerJAX, or private archives skip when those inputs are missing. For help with a single command, try `python3 -B -m seertrace collect --help`.

- [Trace format and evidence levels](SPEC.md) · [Reference projects and pinned revisions](docs/audit.md)
- [Research plan](PLAN.md) · [Progress and open questions](TASKS.md)
- The [desktop collection trial](docs/playback.md#measured-trial) covered 20 matches and 684 turns. The [two-account merge](docs/history.md#首次合并) yielded 40 matches and 1,216 turns. These figures reflect the records visible during those trials.

## License

SeerTrace's original code, documentation, and examples are available under the [PolyForm Noncommercial License 1.0.0](LICENSE). The source is publicly available for noncommercial use. The license permits personal study, noncommercial research, and experimentation, as well as modification and distribution under its terms. It includes specific provisions for educational institutions, public research organizations, and other listed organizations.

When distributing copies, include the license text or the [official license URL](https://polyformproject.org/licenses/noncommercial/1.0.0) and preserve all `Required Notice:` statements supplied by the licensor. Commercial uses outside the license require separate permission.

The commercial restriction means this license falls outside the [Open Source Definition](https://opensource.org/osd). Rights to third-party code, game assets, and battle data remain with their respective holders. This section summarizes the terms. See [LICENSE](LICENSE) for the full agreement.
