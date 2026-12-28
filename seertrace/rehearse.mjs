// Offline driver for the pinned Fight Lab engine. Only receives anonymized inputs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const engine = await import(pathToFileURL(join(process.argv[2], 'engine.mjs')));
const { games, species, types, relations, moves } = JSON.parse(readFileSync(0, 'utf8'));
const data = {
  types, relations, effects: [],
  monsters: Object.entries(species).map(([id, Type]) => ({
    ID: +id, Type, DefName: 'pet-' + id, fifthMoveIds: [], regularMoveIds: [],
  })),
  moves: moves.map(m => {
    assert(!m.unsupported && !m.bad_width.length && !Object.keys(m.limitations).length);
    const move = {
      ID: m.id, Name: m.name, Category: m.category, Type: m.type, MaxPP: m.max_pp,
      Accuracy: m.accuracy, MustHit: +m.must_hit, CritRate: (m.crit_rate ?? 0) / 6.25,
      Power: m.power, Priority: m.priority, AtkNum: m.atk_num,
      SideEffect: m.effects.map(([id]) => id), SideEffectArg: m.effects.flatMap(([, a]) => a),
    };
    assert.deepEqual(engine.parseEffects(move).map(e => [e.id, e.args]), m.effects);
    return move;
  }),
};
for (const game of Object.values(games)) {
  for (const pet of game.teams.flat()) {
    const pool = data.monsters.find(m => m.ID === pet.species).regularMoveIds;
    for (const id of pet.kit) if (!pool.includes(id)) pool.push(id);
  }
}

function action(choice, team) {
  if (choice.action_type === 'skill') return choice.skill_id;
  assert.equal(choice.action_type, 'switch');
  const slot = choice.slot - 1;
  assert.equal(team[slot].monsterId, choice.to_pet_id);
  return { type: 'switch', slot };
}

function snapshot(state) {
  return state.fighters.map((f, side) => ({
    slot: state.active[side] + 1, pet: f.monsterId, hp: f.hp, max_hp: f.maxHp,
    pp: Object.fromEntries(f.moves.map(m => [m.id, m.pp])), stages: { ...f.stages },
  }));
}

// These probes have no PP modifiers or extra actions. Stop on undocumented behavior.
function checkTurn(before, choices, events, after) {
  for (const [i, choice] of choices.entries()) {
    const own = events.filter(e => e.side === i);
    const moves = own.filter(e => e.moveId != null).map(e => e.moveId);
    const switches = own.filter(e => e.switchSlot != null).map(e => e.switchSlot + 1);
    if (choice.action_type === 'switch') {
      assert.deepEqual(switches, [choice.slot]);
      assert.deepEqual(moves, []);
      assert.equal(after[i].slot, choice.slot);
      assert.equal(after[i].pet, choice.to_pet_id);
    } else {
      assert.deepEqual(switches, []);
      assert.deepEqual(moves, [choice.skill_id]);
      assert.equal(after[i].slot, before[i].slot);
      const pp = { ...before[i].pp };
      pp[choice.skill_id]--;
      assert.deepEqual(after[i].pp, pp);
    }
  }
}

function play(game, seed, challenger, suit) {
  // Both treatment arms use the exact same PvP panel, including static bonuses.
  const teams = game.teams.map(team => team.map(({species, panel: p, kit}) => ({
    monsterId: species, level: 100, moveIds: kit, soul: { mode: 'off' }, equipment: { suit },
    stats: { hp: p.hp, atk: p.atk, def: p.def, spAtk: p.sp_atk, spDef: p.sp_def, spd: p.spd },
  })));
  let state = engine.createBattle({mode: 'strict', seed, challenger, teams}, data);
  state.teams.forEach((team, i) => team.forEach((f, j) => {
    assert.equal(f.maxHp, teams[i][j].stats.hp);
    assert.equal(f.stats.spd, teams[i][j].stats.spd);
  }));
  const turns = [];
  for (const choices of game.turns) {
    assert(!state.result && state.phase === 'battle', 'script interrupted');
    const submitted = choices.map((c, i) => action(c, teams[i]));
    const before = snapshot(state);
    const offset = state.events.length;
    state = engine.stepBattle(state, submitted, data);
    const events = state.events.slice(offset);
    const uses = events.filter(e => e.moveId != null).map(e => [e.side, e.moveId]);
    const after = snapshot(state);
    checkTurn(before, choices, events, after);
    turns.push({ before, choices, uses, events, after });
  }
  return { seed, challenger, suit, turns, phase: state.phase, result: state.result };
}

const output = [];
for (const [group, game] of Object.entries(games)) {
  for (const seed of [1, 2, 3, 4, 0x12345678, 0x98765432, 0x4cf129ab, 0xee12299f]) {
    for (const challenger of [0, 1]) {
      for (const suit of [null, 'chenxi_zhixing']) {
        output.push({ group, ...play(game, seed, challenger, suit) });
      }
    }
  }
}
console.log(JSON.stringify(output));
