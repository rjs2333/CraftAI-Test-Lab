// Only runs beside a newly staged CI client. Never take endpoint settings from the host.
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { readScope, readGap } from './receipts.mjs';
import { resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const mark = (name, value = '') => writeFileSync('run/trial.' + name, value, {flag:'wx'});
const check = ok => { if (!ok) throw Error('probe mismatch'); };
const signal = AbortSignal.timeout(40 * 60_000);
async function wait(name) {
  while (!existsSync('run/trial.' + name)) await delay(250, null, {signal});
}

// The public lane exercises the game's MCP wire without access to private plugin sources.
async function protocol({port, token}) {
  let id = 0;
  async function rpc(method, params = {}) {
    const notify = method === 'notifications/initialized';
    const res = await fetch('http://127.0.0.1:' + port + '/mcp', {
      method:'POST', redirect:'error', signal:AbortSignal.timeout(30000),
      headers:{Authorization:'Bearer ' + token, 'Content-Type':'application/json', Accept:'application/json'},
      body:JSON.stringify({jsonrpc:'2.0', id:notify ? undefined : ++id, method, params})
    });
    check(res.ok);
    if (notify) return res.body?.cancel();
    const reply = await res.json();
    check(reply.id === id && reply.result && !reply.error);
    return reply.result;
  }
  async function call(name, args) {
    const result = await rpc('tools/call', {name, arguments:args});
    check(!result.isError && result.content.length === 1);
    return result.content[0].text;
  }
  const init = await rpc('initialize', {protocolVersion:'2025-03-26', capabilities:{},
    clientInfo:{name:'atm10-trial', version:'1'}});
  check(init.serverInfo.name === 'numen-mcp');
  await rpc('notifications/initialized');
  const roster = await call('list_companions', {});
  const ids = [...roster.matchAll(/\(id: ([a-f0-9-]{36})\)/gi)];
  check(ids.length === 1);
  const companion = ids[0][1];
  async function query(code) {
    const result = await call('lua', {companion, code});
    return /^ok · 1 call · \d+ s\r?\nreturned: ([^\r\n]+)\s*$/.exec(result)[1].split('|');
  }
  const scope = readScope(await query('return workshop.desktop.scope()'), companion);
  const [world, owner, , dim] = scope;
  const args = [world, owner, dim, 'minecraft:iron_ingot', 32].map(x => JSON.stringify(x)).join(',');
  return async () => {
    const fields = await query('return workshop.desktop.bag_gap(' + args + ')');
    return readGap(fields, scope);
  };
}

let instance;
async function worldProbe(config) {
  const {default:world} = await import('../../plugin/src/index.js');
  const {readMineAiFile} = await import('../../plugin/webui/client.js');
  const events = [];
  const store = {latestCursor:()=>events.length, get:n=>events[n-1],
    range:({fromCursor=1})=>events.filter(e=>e.cursor>=fromCursor)};
  const botDir = resolve('run/trial-host');
  mkdirSync(botDir);
  instance = world.create({cfg:{enabled:true},botDir});
  await instance.start({store});
  const invoke = (method,...args)=>instance.webUi('zh').invoke('game-connection', method, args);
  const settings = await readMineAiFile({name:'mcp_server.json',size:config.length,text:async()=>config});
  const roster = await invoke('discover',...settings);
  check(roster.companions.length === 1);
  check((await invoke('pair',roster.companions[0].id)).access === 'read_only');
  const tool = instance.tools().find(t=>t.name==='craftai_bag_gap');
  const call = async () => JSON.parse((await tool.handler({item:'minecraft:iron_ingot', target:32})).text);
  return async () => {
    check((await call()).reason === 'desktop_request_required');
    events.push({source:'desktop-pet',origin:'external',type:'desktop-pet.message',
      cursor:events.length+1,ts:new Date().toISOString(),
      meta:{via:'chat',text:'你自己背包有多少铁锭，凑 32 个还差多少？'}});
    const r = await call();
    check(r.status === 'observed' && r.inventory === 'companion_main_and_hotbar' && r.item === 'minecraft:iron_ingot');
    return [r.quantity,r.target,r.shortfall,r.observedTick];
  };
}

let phase = 'start';
try {
  check(existsSync('run/trial.enabled') && ['world','companion'].includes(process.env.SCENARIO));
  await wait('ready');
  phase = 'connect';
  const config = readFileSync('run/config/numen/mcp_server.json','utf8');
  const local = JSON.parse(config);
  check(local.host === '127.0.0.1' && Number.isInteger(local.port) && local.token);
  const read = process.env.SCENARIO === 'world' ? await worldProbe(config) : await protocol(local);
  phase = 'first';
  const first = await read();
  check(first[0] === 5 && first[1] === 32 && first[2] === 27 && Number.isSafeInteger(first[3]) && first[3] >= 0);
  mark('first');
  await wait('changed');
  phase = 'second';
  const second = await read();
  check(second[0] === 12 && second[1] === 32 && second[2] === 20 &&
    Number.isSafeInteger(second[3]) && second[3] > first[3]);
  if (instance) await instance.stop();
  mark('done',JSON.stringify({scenario:process.env.SCENARIO, readings:[first,second]}));
} catch {
  mark('failed',phase);
  process.exitCode = 1;
}
