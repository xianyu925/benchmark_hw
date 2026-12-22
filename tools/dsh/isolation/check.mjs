import {shell} from './workspace.mjs';
import {mkdtemp, writeFile, mkdir, rm, readFile} from 'node:fs/promises';
import {join, resolve} from 'node:path';
import assert from 'node:assert/strict';

const dir = await mkdtemp(resolve('runs', 'isolation-test-'));
try {
  const workspace = join(dir,'workspace');
  const cfg = JSON.parse(await readFile('experiments/dsh-flash-isolated.json'));
  await mkdir(workspace);
  await writeFile(join(dir,'private.txt'),'not visible');
  await writeFile(join(workspace,'public.txt'),'public');
  const result = await shell({workspace, image: cfg.docker_image},
    'set -e; test ! -e ../private.txt; test ! -e /var/run/docker.sock; ' +
    'test -z "$DEEPSEEK_API_KEY"; test ! -e /sys/class/net/eth0; ' +
    'test "$(ls -A)" = public.txt; cat public.txt > result; python3 -V');
  assert.equal(result.code,0,result.stderr);
  assert.equal(await readFile(join(workspace,'result'),'utf8'),'public');
  console.log('PASS: workspace read/write, sibling hidden, no key, no eth0 or docker socket', result.stdout);
} finally {
  await rm(dir,{recursive:true,force:true});
}
