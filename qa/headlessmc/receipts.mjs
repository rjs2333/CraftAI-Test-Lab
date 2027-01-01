const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const decimal = /^(?:0|[1-9]\d*)$/;

export function readScope(fields, companion) {
  const [wire, world, owner, selected, dimension] = fields;
  if (fields.length !== 5 || wire !== 'CWDS1' || ![world, owner, selected].every(id => uuid.test(id))
      || selected !== companion || dimension !== 'minecraft:overworld') {
    throw Error('invalid scope');
  }
  return fields.slice(1);
}

export function readGap(fields, scope) {
  if (fields.length !== 9 || fields[0] !== 'CWDSB1' || !scope.every((id, i) => fields[i+1] === id)) {
    throw Error('unexpected inventory scope');
  }
  const numbers = fields.slice(5);
  if (!numbers.every(s => decimal.test(s) && Number.isSafeInteger(Number(s)))) {
    throw Error('invalid inventory reading');
  }
  return numbers.map(Number);
}
