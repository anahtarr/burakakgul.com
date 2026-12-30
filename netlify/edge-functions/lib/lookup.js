import ranges from './ranges.js';

const parse = text => text ? text.split(' ').map(value => BigInt('0x' + value)) : [];
const tables = Object.entries(ranges).map(([name, list]) => [name, { v4: parse(list.v4), v6: parse(list.v6) }]);

function toNumber(ip) {
  let address = String(ip || '').trim().toLowerCase().split('%')[0];
  if (address.startsWith('::ffff:') && address.includes('.')) address = address.slice(7);

  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(address)) {
    const parts = address.split('.').map(Number);
    if (parts.some(part => part > 255)) return null;
    return ['v4', parts.reduce((total, part) => total * 256n + BigInt(part), 0n)];
  }

  if (!/^[0-9a-f:]+$/.test(address) || !address.includes(':')) return null;
  const halves = address.split('::');
  if (halves.length > 2) return null;
  const head = halves[0] ? halves[0].split(':') : [];
  const tail = halves[1] ? halves[1].split(':') : [];
  const missing = 8 - head.length - tail.length;
  if (halves.length === 1 ? missing !== 0 : missing < 0) return null;
  const groups = [...head, ...Array(missing).fill('0'), ...tail];
  if (groups.some(group => !/^[0-9a-f]{1,4}$/.test(group))) return null;
  return ['v6', groups.slice(0, 4).reduce((total, group) => total * 65536n + BigInt('0x' + group), 0n)];
}

// Sorted, non-overlapping [start, end, start, end, ...] pairs.
function contains(list, value) {
  let low = 0;
  let high = list.length / 2 - 1;
  while (low <= high) {
    const middle = (low + high) >> 1;
    if (value < list[middle * 2]) high = middle - 1;
    else if (value > list[middle * 2 + 1]) low = middle + 1;
    else return true;
  }
  return false;
}

/** Name of the data-centre network an address belongs to, or '' for any other. */
export function networkOf(ip) {
  const parsed = toNumber(ip);
  if (!parsed) return '';
  const [version, value] = parsed;
  return tables.find(([, table]) => contains(table[version], value))?.[0] || '';
}
