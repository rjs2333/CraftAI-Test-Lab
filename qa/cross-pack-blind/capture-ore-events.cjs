'use strict';
// Offline replay of only the two reviewed publisher recipe files. No live KubeJS or game.
const vm = require('node:vm');
const chunks = [];
process.stdin.setEncoding('utf8');
process.stdin.on('data', s => chunks.push(s));
process.stdin.on('end', () => {
  const source = chunks.join('');
  if (source.length > 250000) throw new Error('oversize reviewed recipe source');
  const events = {removed: [], added: {}};
  const bridge = Object.freeze({
    remove(selector) { events.removed.push(selector.id); },
    custom(recipe) {
      return Object.freeze({ id(id) { events.added[id] = structuredClone(recipe); } });
    }
  });
  vm.runInNewContext(source, Object.freeze({ServerEvents:Object.freeze({recipes(fn) { fn(bridge); }})}),
                     {timeout:1000,contextCodeGeneration:{strings:false,wasm:false}});
  process.stdout.write(JSON.stringify(events));
});
