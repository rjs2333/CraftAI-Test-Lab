import test from 'node:test';
import assert from 'node:assert/strict';
import { readScope, readGap } from './receipts.mjs';

const world = '00000000-0000-0000-0000-000000000001';
const owner = '00000000-0000-0000-0000-000000000002';
const companion = '00000000-0000-0000-0000-000000000003';
const scope = [world, owner, companion, 'minecraft:overworld'];

test('only the selected companion in the original scope is accepted', () => {
  assert.deepEqual(readScope(['CWDS1', ...scope], companion), scope);
  assert.throws(() => readScope(['CWDS1', ...scope], owner));
  assert.throws(() => readScope(['CWDS1', ...scope, 'extra'], companion));
  for (const i of [0, 1, 2]) {
    const bad = scope.with(i, '-'.repeat(36));
    assert.throws(() => readScope(['CWDS1', ...bad], bad[2]));
  }
  assert.throws(() => readGap(['CWDSB1', ...scope.with(1, world), '5', '32', '27', '1'], scope));
});

test('an empty tick is not zero, and every count must be a canonical decimal', () => {
  const gap = (...values) => readGap(['CWDSB1', ...scope, ...values], scope);
  const valid = ['5', '32', '27', '0'];
  assert.deepEqual(gap(...valid), [5, 32, 27, 0]);
  for (const i of valid.keys()) {
    for (const invalid of ['', ' ', '00', '-1', '5.0', '5e0', '9007199254740992']) {
      assert.throws(() => gap(...valid.with(i, invalid)), /invalid inventory reading/);
    }
  }
});
