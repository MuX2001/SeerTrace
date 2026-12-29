# Two-account trials

## Feasibility

The [June 2025 official update](https://www.taptap.cn/moment/687695354128236754) describes numbered free-mode rooms. The [community mode guide](https://wiki.biligame.com/seer/巅峰圣战) describes room and friend controls. The experimental [headless room check](rooms.md) verified seating and keepalive with two accounts. It ends before either side readies. Close the check before using the same accounts for a supervised pilot. Check the actual build for room visibility, participant restrictions, rule overrides, recording and whether each seat can select an action independently. A separate [automated pilot](duel.md) completed eight P0/P1 matches on the two test accounts. This guide describes independent human observations for on-screen comparisons. The automated client has no official endorsement.

Use two user-owned accounts with mutual agreement. Sign in separately in the official client. The room creator arranges a restricted match with the other account. Confirm the other seat before starting. If either client lacks a private option, an unknown player can join the battle, or the rules differ from the agreed setup, stop that trial. Keep notes on missing or canceled trials. Avoid public matching. Keep identifying screenshots, codes and credentials out of the plan.

## Prepare independent choices

Use [private-plan.json](../examples/private-plan.json) for the shape only. Set up a local directory for a new study and keep inputs private. Replace placeholder builds and IDs before use.

```bash
umask 077
study="$(date +%F_%H%M%S)_private"
inputs="$HOME/workspace/data/seer-trace/$study"
out="$HOME/workspace/runs/seer-trace/$study"
vault="$HOME/workspace/data/seer-trace/objects"
mkdir -p "$inputs" "$out/views"
plan="$inputs/plan.json"
cp examples/private-plan.json "$plan"
```

Record the region, client version, mode, rules, titles, suits, exact teams, skill sets, starting resources and effective stats. Use `build` for additional known setup fields. Record uncontrolled modifiers and the stopping rule under `rules`. Select the turn and eligible outcomes before the study. Set a unique experiment name for each new series. Even whitespace changes the plan hash. Freeze this file before issuing cards.

Bring only the listed active pets. Empty both reserve bags unless the plan explicitly requires specific reserves. List those pets by side in `rules` and check both bags before each match. Reserve effects can change HP even when those pets never enter battle.

```bash
python3 -B -m seertrace schedule "$plan" --side player > "$out/player.jsonl"
python3 -B -m seertrace schedule "$plan" --side enemy > "$out/enemy.jsonl"
```

One line per scheduled trial shows only that participant's team and choices. Global text is shared. The `first_host` setting alternates the planned room creator. Actual engine host and initiative remain unknown unless independently observed. Each operator follows their own card. The current script supports one planned input per listed turn. Record interruptions, forced replacements and deviations separately.

## Record a view

Use one UTF-8 notes document per perspective per trial. [fixture-notes.json](../examples/fixture-notes.json) illustrates syntax with invented readings. Leave it labeled as a fixture. Transcribe actual readings into fresh files.

- Use schema `seertrace.notes/v1`, origin `private_live`, `private_agreed` true, the one-based `trial`, and `perspective` equal to `player` or `enemy`. The agreement is an operator declaration. Omit `match_id` for planned trials. The importer derives it from the plan and trial number.
- Copy `region`, `mode`, `client_version` and `split` from the plan after checking them. Give `played_at` as ISO time with UTC offset or null. Record who created the room as `room_creator` and the displayed host flag as `host`. Each value is `player` or `enemy` in the shared orientation. Omit any role you did not observe. Never infer one role from the other or from the schedule.
- Within each turn record the operator's own confirmed selection as `intent`. Record both observed executions as separate `action` events in displayed order. Use `order=reported` only for an observed sequence and `basis=reported` only for readings. Never promote the script to observations. Include `second`, `frame` or `part` when available.
- Record a visible nonexecution as `not_executed`, a forced switch as `replacement`, and missing evidence as `gap` with a reason. Keep impact, settlement and next selection separate. The [contract](../SPEC.md) defines supported events. Save each view even on disagreement.
- For an observed replay screen use origin `unity_replay_view`. Attach the same plan and trial only when the link is established. Otherwise supply a separate `match_id` and omit `--plan`. The native binary group remains an independent view.

For each real notes file, run the following with its own trial and perspective. Add `--evidence "$media"` to retain a redacted clip or image alongside the input. This stores bytes without extracting events.

```bash
trial=1
side=player
python3 -B -m seertrace ingest notes "$inputs/$trial-$side.json" \
  --plan "$plan" --archive "$vault" > "$out/views/$trial-$side.jsonl"
python3 -B -m seertrace verify "$out"/views/*.jsonl --archive "$vault"
python3 -B -m seertrace order-study "$plan" "$out"/views/*.jsonl \
  --turn 1 --archive "$vault" > "$out/order.json"
```

## Interpret a paired order study

Use only the two live views per trial. A trial contributes once to the prespecified turn if both operators confirm their own scripted skill, both report exactly the two matching executions and agree on the first side. Missing views or turns, ambiguous order, interruption events, conflicting reports of the same role and deviations yield exclusion reasons. Duplicate perspectives or mixed plans fail validation. The code cannot detect unrecorded interruptions.

For each eligible trial, `paired` lists the first side to act and the two roles. Each role is null unless both operators reported it consistently. A difference between the creator and the displayed flag is retained. The `by_reported_host` summary also accepts a single uncontested host reading. Use the paired rows to compare creator and host in [speed controls](probes.md).

The output reports the player-first count, eligible denominator and Wilson 95% interval separately by reported host, including unknown. An empty stratum has no estimated probability. The interval assumes independent Bernoulli trials with stable probability within each stratum. Early KOs and skipped actions can preferentially hide a slower choice. Report all exclusions and the conditional estimand. These counts alone cannot identify a speed tie rule. Repeated accounts, patch changes and alternation coupled with time can also bias comparisons.
