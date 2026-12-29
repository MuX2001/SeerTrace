# SeerTrace specification

## Evidence contract

The unit of evidence is **one view of one source match**, possibly a fragment. Preserve the bytes available to the collector, source identity, observation order, time resolution, provenance, missingness and uncertainty. The game client may aggregate, censor, round or reorder what it displays. A consistent encoding alone cannot establish the underlying mechanic.

There are two independent acquisition paths.

1. For a private experiment, use consenting operators on user-owned accounts with official controls or the bounded [P0/P1 two-account runner](docs/duel.md) on the authorized pair. Keep the configuration, each side's intended inputs, observed execution and outcome separate. A recorded choice may fail to execute. A forced replacement may add a decision without advancing the battle round.
2. For historical matches, use the [headless account history command](docs/history.md) or open history through the official client. Replays can be selected individually or with the optional [desktop helper](docs/playback.md). The offline collector inventories local files, archives them and parses supported layouts. A filmed or transcribed view of the replay has different evidence quality. A saved history listing supplies no turn events.

The offline readers, local cache collector and desktop helper do not read credentials or authenticate. With explicit execution, `history` signs in once to read the selected account’s combined list and closes the session before fetching its listed replay files. The optional desktop helper sends foreground mouse input on the history and playback screens. Its observations of UI transitions and local file arrivals are separate from the archived events. The desktop cache is a measured implementation detail with no compatibility guarantee.

The separate [rooms](docs/rooms.md) command reads a local account file. Only explicit execution authenticates and exchanges game messages to create, join, monitor and release numbered rooms. This experimental client has no official endorsement. A verified pair describes the two seats at observation time. It supplies no battle decisions, trajectory, replay access or evidence of long-term isolation. Keep its credentials and session data out of plans, runs and archives. No public matching, battle actions, traffic inspection or client changes are involved.

The separate [two-account runner](docs/duel.md) can change active slots temporarily, restore HP/PP through free recovery, and play the fixed P0/P1 scripts to completion. It checks both seats before readying. It records local sends, acknowledgements, transitions and settlement independently for each account. The offline review links the two journals to the observed changes in both histories. Mode 6 private replay checks require matching references and participants, each own roster, all rounds and the ending. The normalized replay uses roster order. The observation table uses the fixed experimental roles.

The [resource audit](docs/resources.md) keeps private snapshots separate from battle evidence. Explicit execution of `seertrace.resources` uses the existing account reader and login client for inventory queries. `seertrace.inventory-source/v1` journals are scoped by account alias and linked by exact digests when continued. Per-pet views (`seertrace.pet/v1`) retain measured builds and source locators. The offline comparison (`seertrace.resources/v1`) separates observed slots, catalog options, mapping conflicts and rule coverage. Generated trial drafts are unverified and never execute automatically.

The optional [offline rehearsal](docs/probes.md) checks a private handoff against an inventory audit. Its `seertrace.rehearsal/v1` files carry origin `simulation` and keep submitted actions separate from engine events. They cannot serve as live notes, replay views or calibration evidence.

## Architecture

[![SeerTrace architecture showing replay collection, offline reconstruction, two-account trials, and comparison of submitted actions with recorded outcomes](SeerTrace-Architecture.svg)](SeerTrace-Architecture.svg)

The replay archive accepts files from account history and the local Unity cache. In a private trial, SeerTrace aligns both players’ logs with the matching replay by participant and turn. This lets reviewers compare submitted actions with recorded outcomes.

Other readers accept operator notes with an optional plan and media, authorized JSON exports, and public transcripts. They use the same validation pipeline. History listings have their own index.

[storage](seertrace/storage.py) uses SHA-256 of exact bytes, exclusive creation and checked reuse. [cache](seertrace/cache.py) groups replay parts, [collect](seertrace/collect.py) produces the dated run. [pipeline](seertrace/pipeline.py) dispatches independent readers. A reader receives bytes by role, never a simulator. It can be rerun from the archive. [model](seertrace/model.py) is the executable v1 contract. [calibration](seertrace/calibration.py) and [order](seertrace/order.py) consume observations without writing inferred values back.

Python and JSON Lines are the first implementation because both binary formats and granularity are still under investigation. The batch fits in memory at measured scale. Keep file interfaces independent of SeerJAX, PySeer, Suffocat and other reference code. Reassess streaming, a database or a compiled reader only after measurements.

## Trajectory v1

One UTF-8 JSON object per line. A standalone JSON object is also a valid one-record batch. Reject duplicate JSON keys and non-finite numbers. Numeric IDs and counters use integers, never booleans. Omit unknown measurements. A nullable metadata field means unknown. Explicit zero, an observed empty list and an absent list differ. No forward fill, simulator defaults or automatic conflict resolution.

| Field | Interpretation |
| --- | --- |
| `schema` | `seertrace.trajectory/v1`. Change the version for incompatible semantics. |
| `adapter`, `origin` | Valid pairs below. Operator statements are declarations. Origin is never inferred from a matching field name. |
| `match_id` | Opaque group key. Unique view key combines match, origin and perspective. A file digest identifies an artifact, never proof of statistical independence. |
| `split` | `development`, `fit`, `holdout`, `external` or `unsplit`. Every view of a known match must share the split within a batch. |
| `context` | Required nullable `region`, `mode`, `client_version`, `played_at`. Optional `room_creator` and `host` identify the observed creator and displayed host independently by side. Other fields include perspective, trial number, source date, public video reference or native layout facts. Publication, collection, folder and match dates are separate. |
| `sources` | Role → `{sha256, bytes}`. The digest is lowercase hex over the exact source file. Native roles are numbered strings, optional `bp` and the local grouping descriptor `index`. |
| `turns` | Nonempty array of `{turn, order, events}` with optional independent `server_round`. Nonnegative strictly increasing turn labels. Gaps allowed. Keep multiple decisions and replacement windows within a turn. |
| Event | `{kind, side, data, basis, ref}`. Array index is the stable sequence within this view. The identity of a measurement includes its source, turn, event index and field. |
| `side` | `player` or `enemy`, null for match-level events. Native labels follow the two ready rosters. Video labels are actor/foe or screen left/right. Operator notes share a fixed orientation even on the other screen. A side label implies neither account ownership nor host. |
| `basis` | `reported` means the named source directly supplies the reading under the documented field interpretation. `candidate` denotes ambiguous recognition. `inferred` denotes a hypothesis. Separate the events if the bases differ. Fixtures and simulation remain marked at the source level. |
| `ref` | `asset` names a source role. `path` is a JSON pointer, one-based `L<number>` plus optional pointer for JSONL, or the native byte locator. Optional `part`, `second`, `frame`, `read_second` locate the original observation. Equal seconds give no subsecond precedence. |

| Adapter | Origin and scope |
| --- | --- |
| `unity` | `unity_replay` from downloaded native fragments. [Layout and tests](docs/unity.md). |
| `notes` | `private_live` for agreed live trials, `unity_replay_view` for UI transcription, `simulation` for a manually described simulator output, `fixture` for invented examples. |
| `deepsee` | `local_capture` from a cleaned final battle JSON, based on the producer source. |
| `astra-field`, `astra-previews` | `community_video`. Field transcription and sparse preview candidates have different readers. |

A `seertrace.history/v1` object from `sequ` (JSON) or `cn-history` (binary) is a separate list of metadata entries. The binary adapter reports the account-relative result only when the winner resolves to a participant. Keep raw responses private. The [headless reader](docs/history.md) binds each unique reference to both actors, mode, ordered draft and validated turns before accepting a trajectory. A `seertrace.cache/v1` row from `discover` indexes a local group, with file count, draft presence, status, manifest and any parser diagnostic. The descriptor stored under `index` contains only the dated folder label and digest of the group stem.

### Timelines and measurements

- `order=reported` means that the source supplies an action sequence. `source` preserves binary record order. `unknown` preserves statements without assigning initiative. Neither array order nor a UI refresh establishes engine priority.
- `intent`, `action`, `not_executed` and `replacement` use a tagged choice. A skill has `skill_id`, an item has `item_id`, and a switch has `to_pet_id` with optional one-based `slot`. `replacement` requires a switch. Native `change` leaves the reason unresolved. Never key an instance by species alone.
- `snapshot` has a phase and one or more of pet ID, slot, integer HP, maximum HP, displayed HP percentage, PP by skill ID, sparse stages, statuses or signs. Phases are opening, selection, impact, post_action, settlement, turn_end, next_selection and unknown. A settlement block can differ from the next stable selection. The status ID namespace follows its reader.
- `hit` describes the target. Optional zero-based `action_index` refers to a preceding skill in this turn's action list. Damage, hit count, immediate target HP and percentage endpoints stay distinct. `float` holds a signed display value and color. Do not add floats to HP deltas. `stage_icons` preserves the six readings without guessing an icon identity.
- Native `draft`, `roster`, `phase`, `change`, `item_record` and `attack_block` retain decoded record fields. The reference vocabulary `first` and `result` preserves DeepSee-R reports separately. `coverage`, `portrait` and `banner` identify preview quality and candidates. `gap` states a reason. `end` closes a view and may leave the winner unknown. No event follows it.
- The archive is the lossless layer. Unsupported source fields, opaque binary sections and omitted identifiers stay there. For `ingest` use `--archive` to store inputs. Without it, retain the original files yourself. An attachment hash establishes provenance only. No OCR is implied.

## Scientific use and downstream boundary

The sibling specification (`seer-jax/SPEC.md`) separates simulator code parity from empirical calibration. SeerTrace never imports JAX. The optional one-way export targets seerjax.replay (`seer-jax/seerjax/replay.py`), which consumes only its allowlist. `project` preserves turn numbers, projected opening IDs, ordered reported actions and their unambiguous linked readings. It maps next-selection snapshots to `hp` and turn-end or native settlement snapshots to `state`. Unsupported events can leave gaps. The projection metadata records the origin, split, canonical trajectory digest and counts of entirely skipped events. It does not enumerate every dropped subfield.

Keep PP, percentages, missing observations, slot identity, stage timing, inferred state and raw references in the full trace. The export excludes fixtures, simulations, candidate and inferred events, intents and replacement decisions. Native action fields require an [explicit tentative interpretation](docs/unity.md#calibration). No policy may consume these joined, retrospective or private fields.

For differential tests pin simulator revision, adapter version, source and parameter hashes, date, mode and configuration. Compare discrete fields before synchronization. Keep continuous replay, teacher-forced resynchronization and simulator-to-simulator checks separate. Missing predictions, conflicting fields and prediction-only fields are distinct. Unknown random draws require feasible sets or uncertainty intervals. Report the first comparable difference and all upstream ambiguities. Never convert a structural match count to a rule accuracy score.

Deduplicate known aliases across imports before assigning whole matches to calibration and blind evaluation. Group by version and patch. Raw keys cannot detect cropped video copies or independently renamed exports. The private corpus used during format discovery is unsplit and unsuitable for a blind claim. Hold back new matches before inspecting outcomes.
