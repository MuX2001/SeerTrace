# Unity replay collection and evidence

## Login and retrieval

The local Windows installation has SeerLauncher and its NewSeer Unity client. Sign in through the launcher with the account owner present. The [official Taomee FAQ](https://www.taptap.cn/moment/677238891467507739) identifies the account system. The [October 2025 release notes](https://www.taptap.cn/moment/733374714159826778) describe profile access to replays. The [August 2026 change](https://www.taptap.cn/moment/839925319098960411) adds draft playback for new records, making capture date relevant. [Community UI documentation](https://wiki.biligame.com/seer/巅峰圣战) describes 详情, 回放, pause, 详细战报 and round navigation. Check availability on the specific region and build.

During operator playback in this session the local directory went from 35 files in one group to 104 in four, then 221 in nine. The Unity play log contained BattleRecorder and WatchPeakBanPick references. No session tokens, network requests, application modifications or automated sign-in were necessary. The new local evidence supersedes the earlier negative file search recorded in the sibling calibration notes. A later [headless acquisition](history.md) independently retrieved 20 previously uncached matches. Server retention, whether seeking fetches all parts, and cache expiry remain unknown.

## Repeatable commands

For supervised batch selection in an already signed-in Windows client, see [desktop playback](playback.md). The commands below read files independently of that helper.

Use the project root. Without a supplied path, `collect` uses `SEERTRACE_RECORD` or asks Windows PowerShell for the current profile and translates it with `wslpath`. It does not launch a game. The collector creates a private dated directory and prints its path.

```bash
umask 077
python3 -B -m seertrace collect
# Alternatively, give an authorized directory on any Linux machine.
python3 -B -m seertrace collect "$record_dir" --workspace "$HOME/workspace"
```

For an inventory without archival, then retention of just one chosen group, set `record_dir` to the record root and `key` to the corresponding 64-character result. Inventory parses local files in memory to report coverage.

```bash
vault="$HOME/workspace/data/seer-trace/objects"
python3 -B -m seertrace discover "$record_dir"
python3 -B -m seertrace ingest unity "$record_dir" --group "$key" --archive "$vault"
```

Set `previous_run` to the directory printed by `collect` for the run to verify.

```bash
run="${previous_run:?Set previous_run to the collection directory}"
vault="$HOME/workspace/data/seer-trace/objects"
python3 -B -m seertrace verify "$run/trajectories.jsonl" --archive "$vault"
python3 -B -m seertrace from-index "$run/cache-index.jsonl" --archive "$vault" \
  | cmp - "$run/trajectories.jsonl"
SEERTRACE_UNITY_RUN="$run" SEERTRACE_ARCHIVE="$vault" TMPDIR="$HOME/workspace/scratch" \
  python3 -B -m unittest discover -s tests -v
```

The same index is retained at `data/seer-trace/manifests/<index_sha256>`. An index may contain unsupported groups. Select one supported `--group` for strict replay. `collect` returns 1 if it archived groups it could not parse, with details in the index. Input, filesystem or validation errors return 2. `verify` checks each referenced hash, rebuilds all views from each supplied input group, and checks the normalized batch. It cannot detect an entirely omitted input group. Compare against the archived inventory for that check. A writer may append new files during a directory scan. Rerun after viewing, use the newer snapshot for the same group, and keep both indexes for provenance.

### Check for changes

After another playback, use the same source directory as the previous collection. Pass the previous run directory, a saved index or a retained index by digest.

```bash
python3 -B -m seertrace collect --since "$run"
```

The `changes` section in the new summary compares day, group key and part. Unchanged bytes with new timestamps count as unchanged. `net_files` can be zero even if bytes changed or a group disappeared and another arrived. In the group list, a missing side of the comparison is null. A change from `partial` to `with_marker` indicates that the later snapshot has an end marker. Check for modified or removed earlier parts before treating it as a simple extension. The comparison trusts the supplied index. Use `from-index` to validate archived sources independently.

## Measured coverage

Observed on WSL2 and Python 3.12.3. The samples came from one installation. Each letter denotes a different cache directory. Dates and raw groups remain private.

| Cache directory | Round counts with final marker | Prefixes without final marker | Uninterpreted bytes at end of each attack block |
| --- | --- | --- | --- |
| A | — | 12, 9 | 44 |
| B | 14 | — | 44 |
| C | 47 | 23 | 44 |
| D | 23, 32, 12, 25 | — | 48 |

Nine groups supplied 221 replay files including nine draft files. The reader consumed 681 length-delimited frames, 197 round settlements, 394 side blocks, 124 pet changes, six item records and 4,512 phase-side readings. All 108 selected draft slots matched the ready rosters. All 394 attack records resolved to the current slot and agreed with their last phase on the status vector and sparse stage readings. The parser requires these checks. Coverage is conditional on this format and those checks.

The 104 earlier files matched the later snapshot byte for byte by SHA-256. Five new groups added 117 files. A later comparison of two 221-file runs found no further changes. Independent reconstruction from archived inputs reproduced the trajectory stream byte for byte.

- 15 rounds had no positive skill ID, 124 had one and 58 had two. All 240 positive IDs were in the corresponding initial slot's skill list. Four had zero attack count. Skill presence alone cannot prove execution or success.
- In the 58 dual-ID rounds, the first block had higher numeric priority in 26 and equal priority in 32. The display order and effects need checking against the UI before using this for priority inference.
- The two raw damage quantities differed in 126 blocks. In 42 blocks the HP cap was zero and the skill list was absent. These sentinels are retained in `attack_block` while both HP fields are omitted from that normalized settlement snapshot.
- Six groups have a final marker whose count matches their settlements. The last file in one 25-round group includes two changes before the marker. They remain after the last settlement. No winner is inferred from the marker side. A missing marker does not establish withdrawal, timeout, loss or truncation cause.

The CSV contains two rows per settlement, including zero skill IDs. `block` is one-based file order. Both rows carry the same contextual change and item lists, so count these once per round. Change entries use side/slot/species, item entries side/item. `final_changes` retains closing-file changes. Use full trajectories for per-phase work. Names, user numbers and pet instance keys are excluded from views. A check for the decimal strings of all 75 distinct account and instance values in the audited batch found no matches in the trajectories, review CSV or default projections. Other data such as lineups or hashes can still identify a match.

## Reader profile

The [parser](../seertrace/unity.py) implements a measured local file profile. Major validation points follow.

1. Group numeric filename components by common stem within a dated directory. Pseudonymize the stem, preserve the raw bytes of each numbered part and optional `bp`. Require contiguous parts starting at zero and a matching four-byte prefix on numeric parts. The prefix's meaning is unknown.
2. Each numbered part contains big-endian frames with a length including a 17-byte header. Validate boundaries, the observed discriminator, expected frame sequences, count fields and full consumption. `byte/N/frame/K/part/J` refers to the frame's zero-based offset in its asset, record code, and zero-based entry. For phase frames J counts side records in sequence. Some fields remain opaque and are skipped by measured length.
3. The opening contains ready rosters (2503), starters (2504) and phase data (2595). The observed ready codes are 2 and 0, with three or six full slots per team. Label the first team player and the second enemy. Never assume which account was local. Resolve by participant and per-pet key internally, then substitute an original one-based slot. In the original six-slot layout, a draft has 300 little-endian bytes. Its team order can differ. Preserve the first three references and check the last six against each team's selected slots. Mode 9 has a variable pool per team, two initial references (`first_two`), three selected slots and explicit zero padding.
4. Round fragments may include an item (2406) or paired phase and change (2595, 2407), followed by phases and settlement (2505). Preserve phase codes and embedded round separately. In this sample 2001 carries the previous round even when the change occurs in the next file. Avoid imposing a single current pet on all pre-change phases. Do not classify the change as voluntary or forced from file position.
5. Require exactly one of the two observed tail lengths to consume both first-round blocks exactly. Keep that layout for the match. Cross-check turn numbers and both sides thereafter. Phases and settlement share a 45-byte status vector and sparse stage triples. Retain nonzero duration entries by zero-based index. For type 1 triples use the reference interpretation of one-based attack, defense, special attack, special defense, speed, accuracy and encoded level minus 6. Missing stages remain missing. Field names and sign unpacking are hypotheses from [the references](audit.md), subject to UI review. Opaque effect payloads and buff details remain in the archive.
6. Handle terminal 2596 separately. Two additional 49-round groups had a zero in the terminal actor field. These emit `marker_actor_raw=0`, `marker_side=null` and `winner=null`. A zero does not establish a draw. Reject nonzero values that fail to resolve to a participant. A contiguous prefix ending in a valid settlement is marked partial. A missing interior part, bad count, unrecognized frame layout, ambiguous slot, inconsistent phase or trailing bytes fails import. No best-effort byte scanning or default moves.

## Calibration

`collect` writes state-only projections. For a chosen key, run the following explicit diagnostic if source-order action fields are useful.

```bash
python3 -B -m seertrace project "$run/matches/$key.json" --native-fields > "$run/tentative-$key.json"
python3 -B ../seer-jax/seerjax/replay.py "$run/tentative-$key.json"
```

The option uses nonzero skill blocks in file order, treating `hurt` as a tentative damage field, plus raw attack counts, priority and item IDs. It does not convert pet changes into commands. This view is unsuitable for driving the simulator without independent input reconstruction. The sibling reader preserved the supported fields of all 18 views (two variants per group). Its whitelist drops the `seertrace` provenance envelope, so keep the source view. Tests of this interface establish representational compatibility only.
