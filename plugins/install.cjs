'use strict'
// Offline, per-user registration. Register via the host CLI before starting foreground browser enrollment.
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const { randomUUID, createHash, verify, createPublicKey } = require('node:crypto')
const { spawnSync } = require('node:child_process')
const { isDeepStrictEqual: same } = require('node:util')
const home = os.homedir()
const win = process.platform === 'win32'
const marker = '.devflow-managed.json'
const mode = {mode: 0o600, flag: 'wx'}
const exists = p => fs.lstatSync(p, {throwIfNoEntry:false})
const object = value => value && typeof value === 'object' && !Array.isArray(value)
const digest = data => createHash('sha256').update(data).digest('hex')
function check(ok, message) {
  if (!ok) throw new Error(message)
}
function privateDir(dir) {
  if (!exists(dir)) fs.mkdirSync(dir, {mode:0o700})
  check(fs.lstatSync(dir).isDirectory(), '目录冲突或为符号链接：' + dir)
  return dir
}
function read(file) {
  check(exists(file)?.isFile(), '文件缺失、冲突或为符号链接：' + file)
  return fs.readFileSync(file)
}
function parse(data) {
  let value
  try { value = JSON.parse(data.toString().replace(/^\uFEFF/, '')) } catch {}
  check(object(value), '配置不是有效 JSON 对象，请先核对文件。')
  return value
}
function collect(root, names) {
  return Object.fromEntries(names.map(name => {
    let dir = root
    for (const part of name.split('/').slice(0,-1)) {
      dir = path.join(dir, part)
      check(exists(dir)?.isDirectory(), '不安全或缺失的子目录：' + dir)
    }
    return [name, read(path.join(root, name))]
  }))
}
function verifyRelease(proof, platform, files, pinned) {
  const der = Buffer.from(proof.public_key, 'base64')
  const fingerprint = digest(der)
  check(fingerprint === proof.fingerprint && (!pinned || pinned === fingerprint),
    '签名公钥与信任指纹不一致，未安装。')
  const key = createPublicKey({key:der, type:'spki', format:'der'})
  const data = Buffer.from(proof.payload,'base64')
  check(proof.algorithm === 'Ed25519' && key.asymmetricKeyType === 'ed25519' &&
    verify(null, data, key, Buffer.from(proof.signature,'base64')), '签名验证失败。')
  const release = parse(data)
  check(release.format === 'devflow-files-v1' && release.client === platform.client &&
    release.base_url === platform.base_url && /^\d{1,8}\.\d{1,8}\.\d{1,8}$/.test(release.version),
    '签名与平台或客户端不符。')
  for (const [name,content] of Object.entries(files)) {
    check(release.files[name] === digest(content), '签名清单与文件不符：' + name)
  }
  return release
}
function compareVersion(a,b) {
  const parts = b.split('.').map(Number)
  return a.split('.').map((v,i)=> Number(v) - parts[i]).find(n=>n!==0) || 0
}
// Some older installers omitted both signed native approval files.
const nativeApproval = ['plugins/devflow/approval.cjs','plugins/devflow/NativeApproval.swift']
const additions = ['plugins/devflow/upload.cjs','plugins/devflow/skills/devflow/references/delivery-review.md']
function installedNames(names,state) {
  const nativeCount = nativeApproval.filter(n=>Object.hasOwn(state.hashes,n)).length
  check(nativeCount === 0 || nativeCount === nativeApproval.length, '原生确认文件清单不完整。')
  return names.filter(n=>!(additions.includes(n) || nativeApproval.includes(n)) || Object.hasOwn(state.hashes,n))
}
function priorState(target, platform, names) {
  if (!exists(target)) return null
  const conflict = '已有非自管或已修改的插件目录，未覆盖：' + target
  check(exists(target).isDirectory() && exists(path.join(target, marker))?.isFile(), conflict)
  const old = parse(read(path.join(target, marker)))
  check(old.schema === 1 && same(old.platform, platform) && object(old.hashes), conflict)
  // Refuse unknown files, edited packages, symlinks and cross-origin replacements.
  function inspect(dir, prefix) {
    for (const entry of fs.readdirSync(dir, {withFileTypes:true})) {
      const name = prefix + entry.name
      if (name === marker) continue
      if (entry.isDirectory()) {
        check(names.some(p => p.startsWith(name + '/')), conflict)
        inspect(path.join(dir, entry.name), name + '/')
      } else {
        check(entry.isFile() && names.includes(name) &&
          digest(read(path.join(dir, entry.name))) === old.hashes[name], conflict)
      }
    }
  }
  inspect(target, '')
  const installed = installedNames(names,old)
  const release = verifyRelease(old.proof, platform, collect(target,installed), old.fingerprint)
  for(const name of additions)check(!release.files[name] || old.hashes[name], conflict)
  check(release.version === old.version, conflict)
  return old
}
function persist(target, files, state, old, register) {
  const temp = fs.mkdtempSync(target + '.stage-')
  const previous = target + '.previous'
  const backup = target + '.prior-' + randomUUID()
  try {
    for (const [name,data] of Object.entries(files)) {
      const out = path.join(temp, name)
      fs.mkdirSync(path.dirname(out), {recursive:true, mode:0o700})
      fs.writeFileSync(out, data, mode)
    }
    fs.writeFileSync(path.join(temp, marker), JSON.stringify(state), mode)
    if (old) fs.renameSync(target, backup)
    try {
      fs.renameSync(temp, target)
      register()
    } catch (failure) {
      if (exists(target)) fs.renameSync(target, temp)
      if (old) {
        fs.renameSync(backup, target)
        try { register() } catch {
          throw Error('已还原旧版文件，但宿主注册失败。请核对宿主 CLI 并重新安装。')
        }
      }
      throw failure
    }
    if (old) {
      if (old.version === state.version) fs.rmSync(backup,{recursive:true})
      else {
        if (exists(previous)) fs.rmSync(previous,{recursive:true})
        fs.renameSync(backup, previous)
      }
    }
  } finally {
    if (exists(temp)) fs.rmSync(temp, {recursive:true})
  }
}
function ideRegistration(target, old, state, unregister = false) {
  const dir = privateDir(path.join(home, state.platform.client === 'cursor' ? '.cursor' : '.codebuddy'))
  const file = path.join(dir, 'mcp.json')
  const before = exists(file) ? read(file) : null
  const data = before ? parse(before) : {}
  if (!Object.hasOwn(data, 'mcpServers')) data.mcpServers = {}
  const servers = data.mcpServers
  check(object(servers), '现有 mcpServers 格式不兼容，未覆盖。')
  state.server = {command:process.execPath, args:[path.join(target, 'plugins/devflow/bridge.cjs')]}
  if (Object.hasOwn(servers, 'devflow')) {
    check(old && same(servers.devflow, old.server), '已有非自管或已修改的 devflow MCP 配置，未覆盖。')
    if (!unregister && same(servers.devflow, state.server)) return () => {}
  } else if (unregister) {
    return () => {}
  }
  if (unregister) {
    check(same(servers.devflow.args, state.server.args), '注册路径不匹配，未修改。')
    delete servers.devflow
  } else {
    servers.devflow = state.server
  }
  return () => {
    const temp = file + '.tmp-' + randomUUID()
    fs.writeFileSync(temp, JSON.stringify(data,null,2) + '\n', mode)
    try {
      if (before) {
        const backup = file + '.backup-' + randomUUID()
        fs.writeFileSync(backup, before, mode)
        console.log('原配置备份：' + backup)
        check(before.equals(read(file)), '配置正在被其他程序修改，请重试。')
        fs.renameSync(temp, file)
      } else {
        // Link only if another process has not created the file in the meantime.
        fs.linkSync(temp, file)
      }
    } finally {
      if (exists(temp)) fs.unlinkSync(temp)
    }
  }
}
function findHost(client) {
  const dirs = (process.env.PATH || '').split(path.delimiter).filter(path.isAbsolute)
  if (process.platform === 'darwin' && client === 'codex') {
    for (const base of ['/Applications', path.join(home, 'Applications')]) {
      for (const app of ['ChatGPT.app','Codex.app']) {
        const resources = path.join(base, app, 'Contents/Resources')
        dirs.push(path.join(resources, 'codex-cli/CodexCLI.app/Contents/MacOS'), resources)
      }
    }
  }
  for (const dir of dirs) {
    for (const ext of win ? ['.exe','.cmd'] : ['']) {
      const file = path.join(dir, client + ext)
      if (!fs.statSync(file, {throwIfNoEntry:false})?.isFile()) continue
      const real = fs.realpathSync(file)
      if (!real.startsWith(__dirname + path.sep)) return real
    }
  }
  throw Error('找不到 ' + client + '，请安装对应 CLI 并确认 PATH。')
}
function cliRegistration(client, target, old) {
  const binary = findHost(client)
  function call(...args) {
    let exe = binary
    let argv = ['plugin', ...args]
    const batch = win && /\.cmd$/i.test(binary)
    if (batch) {
      const parts = [binary, ...argv]
      check(parts.every(p => !/[\r\n"%!^&|<>]/.test(p)), 'Windows 批处理路径含特殊字符，请改用 exe。')
      exe = path.join(process.env.SystemRoot, 'System32', 'cmd.exe')
      argv = ['/d','/v:off','/s','/c','"' + parts.map(p => '"' + p + '"').join(' ') + '"']
    }
    const result = spawnSync(exe, argv, {cwd:home, timeout:60000, encoding:'utf8',
      windowsVerbatimArguments:batch, stdio:['ignore','pipe','pipe']})
    if (codex && args.join(' ') === 'marketplace list --json' && result.status !== 0 &&
        /failed to load marketplace/.test(result.stderr || '') && !result.stderr.includes('devflow-local')) {
      // 一个无关市场缺失时只查询本市场，仍要核对已注册的来源。
      const scoped = parse(call('list','--marketplace','devflow-local','--available','--json'))
      check(Array.isArray(scoped.installed) && Array.isArray(scoped.available), conflict)
      const entries = [...scoped.installed, ...scoped.available]
      for (const item of entries) {
        const src = item.marketplaceSource
        check(item.marketplaceName === 'devflow-local' && src?.sourceType === 'local' &&
          typeof src.source === 'string' && path.resolve(src.source) === path.resolve(target), conflict)
      }
      return JSON.stringify({marketplaces:entries.length ? [{name:'devflow-local',root:target}] : []})
    }
    check(result.status === 0, client + ' plugin ' + args.join(' ') + ' 失败，请检查 CLI 版本和本地市场设置。')
    return result.stdout
  }
  const codex = client === 'codex'
  const conflict = 'devflow-local 已由其他来源注册，未覆盖。'
  let registered
  if (codex) {
    const list = parse(call('marketplace','list','--json')).marketplaces
    check(Array.isArray(list), '无法核对 Codex 市场。')
    const found = list.find(item => item.name === 'devflow-local')
    registered = Boolean(found)
    if (found) check(old && path.resolve(found.root) === path.resolve(target), conflict)
  } else {
    const list = call('marketplace','list')
    registered = list.includes('devflow-local')
    if (registered) check(old && list.includes(target), conflict)
  }
  return () => {
    if (!registered) call('marketplace','add',target)
    call(codex ? 'add' : registered ? 'update' : 'install', 'devflow@devflow-local')
  }
}
function install() {
  check(Number(process.versions.node.split('.')[0]) >= 18, '需要 Node.js 18 或更高版本。')
  const prefix = 'plugins/devflow/'
  const names = [prefix + 'platform.json',prefix + 'bridge.cjs',prefix + 'instructions.md',prefix + 'pairing.cjs',...additions,...nativeApproval]
  const platform = parse(collect(__dirname, [names[0]])[names[0]])
  const {client,base_url} = platform
  check(['codex','codebuddy','codebuddy-ide', 'cursor'].includes(client), '未知客户端。')
  check(typeof base_url === 'string' && /^https?:\/\//.test(base_url) &&
    new URL(base_url).origin === base_url, '平台地址不合法。')
  const ide = client === 'codebuddy-ide' || client === 'cursor'
  if (!ide) {
    names.push(prefix + '.mcp.json', prefix + 'skills/devflow/SKILL.md',
      prefix + '.' + client + '-plugin/plugin.json',
      (client === 'codex' ? '.agents/plugins' : '.codebuddy-plugin') + '/marketplace.json')
  }
  names.push('install.cjs')
  const rollback = process.argv[2] === '--rollback'
  const unregister = ide && process.argv[2] === '--unregister'
  check(process.argv.length === (rollback || unregister ? 3 : 2), '不支持此安装参数。')
  const root = privateDir(path.join(privateDir(path.join(home,'.devflow')), 'marketplaces'))
  const target = path.join(root,client)
  const lock = target + '.lock'
  fs.mkdirSync(lock, {mode:0o700})
  try {
    const old = priorState(target, platform, names)
    if (unregister) {
      check(old, '未找到可验证的受管版本，不改动配置。')
      ideRegistration(target, old, {platform}, true)()
      console.log('已取消本机 MCP 注册，保留插件文件与备份。请在平台核对设备凭证已吊销，并重启宿主。')
      return
    }
    const previous = priorState(target + '.previous', platform, names)
    check(!previous || (old && previous.fingerprint === old.fingerprint), '旧版本来源冲突。')
    if (rollback) check(previous, '没有可回退的已验证版本。')
    const source = rollback ? target + '.previous' : __dirname
    const files = collect(source, rollback ? installedNames(names,previous) : names)
    const proof = rollback ? previous.proof : parse(read(path.join(source, 'devflow-signature.json')))
    const release = verifyRelease(proof, platform, files, old?.fingerprint || process.env.DEVFLOW_SIGNING_FINGERPRINT)
    const {version} = release
    if (!rollback) {
      for (const name of ['README.md','install.cmd','install.command','setup.cjs']) {
        check(digest(read(path.join(source,name))) === release.files[name], '安装附件已更改：' + name)
      }
      if (old) {
        const cmp = compareVersion(version, old.version)
        check(cmp >= 0, '拒绝自动降级。需要回退时请运行 node install.cjs --rollback。')
        check(cmp !== 0 || proof.signature === old.proof.signature, '同版本的签名内容发生变化，请核对发布版本。')
      }
    }
    console.log('Ed25519 公钥 SHA-256：' + proof.fingerprint)
    const hashes = Object.fromEntries(Object.keys(files).map(name => [name,digest(files[name])]))
    const history = [...(old?.history || []), {at:new Date().toISOString(),version,
      action:rollback ? 'rollback' : old ? 'update' : 'install'}].slice(-50)
    const state = {schema:1, platform, hashes, version, fingerprint:proof.fingerprint, proof, history}
    const register = ide ? ideRegistration(target, old, state) : cliRegistration(client, target, old)
    persist(target, files, state, old, register)
    if (rollback) {
      console.log('已恢复 ' + version + '。请重启客户端。')
      return
    }
    console.log(client + ' 安装已完成，等待身份授权 ' + base_url)
    return path.join(target, prefix, 'pairing.cjs')
  } finally {
    fs.rmdirSync(lock)
  }
}
async function main() {
  let pairing
  try {
    pairing = install()
    if (!pairing) return
    await require(pairing).enroll()
    console.log('身份已关联。重启客户端后打开我的任务。')
  } catch (error) {
    console.error(pairing ? '插件已安装，授权未完成。请重新运行安装器。' : 'DevFlow 安装失败：' + error.message)
    process.exitCode = 1
  }
}
main()
