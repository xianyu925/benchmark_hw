import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {defineTool} from '@deepseek-ai/dsh-tools';

const run = promisify(execFile);
export const name = 'verifyflow-workspace';
export const inject = ['tools'];

export async function shell(config, command, signal) {
  const args = ['run', '--pull=never', '--rm', '--network=none', '--read-only',
    '--pids-limit=96', '--cpus=1', '--memory=512m', '--cap-drop=ALL',
    '--security-opt=no-new-privileges', '--tmpfs=/tmp:rw,nosuid,size=64m',
    '--mount', 'type=bind,source=' + config.workspace + ',target=/work',
    '-w', '/work', config.image, 'timeout', '50', 'sh', '-c', command];
  try {
    const {stdout, stderr} = await run('docker', args, {windowsHide:true, signal,
      timeout:60000, maxBuffer:1024*1024, encoding:'utf8'});
    return {code:0, stdout, stderr};
  } catch (err) {
    return {code:err.code ?? -1, stdout:err.stdout || '', stderr:err.stderr || 'Container command failed'};
  }
}

export function apply(ctx, config) {
  const tool = 'workspace_shell';
  ctx.tools.register(defineTool({
    name:tool,
    description:'Run a POSIX sh command in /work. Use ls, cat, grep and python3 (standard library). Read files and write deliverables here. No network. Only /work persists between calls.',
    parameters:{command:{type:'string', required:true, description:'Shell command, including heredocs if needed'}},
    output:{schema:{type:'string'},render:(_args,value)=>[{type:'text',text:value}]},
    async execute({command}, exec) {return JSON.stringify(await shell(config,command,exec.signal));}
  }));
  ctx.tools.guard(exec=>exec.definition.name===tool ? undefined : 'Only workspace_shell is available');
}
