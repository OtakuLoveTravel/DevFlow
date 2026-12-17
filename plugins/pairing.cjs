'use strict'
// One grant per origin, host and local user. The browser only sees a public request id.
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const { isIPv4 } = require('node:net')
const { spawn } = require('node:child_process')
const { createHash, randomUUID } = require('node:crypto')
const { setTimeout: wait } = require('node:timers/promises')
const { client, base_url: base } = require('./platform.json')
// Local client UI language only. No environment values are sent to the platform.
const language = process.env.LC_ALL || process.env.LC_MESSAGES || process.env.LANG || Intl.DateTimeFormat().resolvedOptions().locale
const ui = (zh,en) => /^en(?:[-_.]|$)/i.test(language) ? en : zh
const home = path.join(os.homedir(), '.devflow')
const root = path.join(home, 'plugins')
const scope = client + '-' + createHash('sha256').update(base).digest('hex').slice(0, 20)
const configPath = path.join(root, client + '.json')
const managed = path.join(root, scope + '.key')
const lock = path.join(root, scope + '.pending')
const exists = file => fs.lstatSync(file, { throwIfNoEntry: false })
const privateFile = { flag: 'wx', mode: 0o600 }

function checkOrigin(trusted) {
  const url = new URL(base)
  if (url.origin !== base || !['codex', 'claude', 'codebuddy', 'codebuddy-ide', 'cursor'].includes(client))
    throw Error('DEVFLOW_ORIGIN_MISMATCH')
  if (url.protocol === 'https:') return
  if (url.protocol !== 'http:') throw Error('DEVFLOW_BAD_PROTOCOL')
  if (['localhost', '127.0.0.1', '[::1]'].includes(url.hostname)) return
  if (!trusted || !isIPv4(url.hostname) || !/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(url.hostname))
    throw Error('DEVFLOW_HTTP_UNTRUSTED')
}

function localDirectories() {
  for (const dir of [home, root]) {
    try { fs.mkdirSync(dir, {mode: 0o700}) } catch (e) { if (e.code !== 'EEXIST') throw e }
    const stat = fs.lstatSync(dir)
    if (!stat.isDirectory() || (process.platform !== 'win32' && (stat.uid !== process.getuid() || stat.mode & 0o022)))
      throw Error('DEVFLOW_DIRECTORY_PERMISSIONS')
  }
}

function readPrivate(file) {
  const stat = fs.lstatSync(file)
  if (!path.isAbsolute(file) || !stat.isFile() || stat.size > 16384 ||
      (process.platform !== 'win32' && (stat.uid !== process.getuid() || (stat.mode & 0o077))))
    throw Error('DEVFLOW_FILE_PERMISSIONS')
  return fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '').trim()
}

function readKey(file) {
  const value = readPrivate(file)
  if (!/^[!-~]+$/.test(value)) throw Error('DEVFLOW_KEY_INVALID')
  return value
}

function credential() {
  checkOrigin(true)
  if (exists(managed)) return readKey(managed)
  if (!exists(configPath)) return null
  const config = JSON.parse(readPrivate(configPath))
  // A pre-existing manual credential belongs to precisely one server.
  if (config.base_url !== base) return null
  checkOrigin(config.trusted_http_origin === base)
  return readKey(config.key_file)
}

// Compatibility for installations made with the previous setup.cjs.
function setup(keyFile, trust) {
  const config = {base_url: base, key_file: path.resolve(keyFile)}
  if (trust === '--trust-http=' + base) config.trusted_http_origin = base
  checkOrigin(config.trusted_http_origin === base)
  readKey(config.key_file)
  localDirectories()
  if (exists(managed)) throw Error('DEVFLOW_ALREADY_PAIRED')
  fs.writeFileSync(configPath, JSON.stringify(config), privateFile)
}

async function post(action, body, signal) {
  const controller = new AbortController()
  const abort = () => controller.abort()
  const timeout = setTimeout(abort, 12000)
  signal?.addEventListener('abort', abort, {once: true})
  try {
    if (signal?.aborted) throw Error('DEVFLOW_CANCELLED')
    const response = await fetch(base + '/api/v1/plugin-pairing/' + action, {
      method:'POST', headers:{'Content-Type':'application/json'}, redirect:'error',
      body: JSON.stringify(body), signal:controller.signal
    })
    if (response.status === 429) throw Error('DEVFLOW_PAIRING_BUSY')
    if (!response.ok) throw Error('DEVFLOW_PAIRING_HTTP_' + response.status)
    return await response.json()
  } finally {
    clearTimeout(timeout)
    signal?.removeEventListener('abort', abort)
  }
}

function openPage(url) {
  if (process.env.DEVFLOW_NO_BROWSER === '1') return
  const [program, ...args] = process.platform === 'darwin' ? ['/usr/bin/open', url]
    : process.platform === 'win32' ? ['rundll32.exe', 'url.dll,FileProtocolHandler', url] : ['xdg-open', url]
  const child = spawn(program, args, {stdio:'ignore', detached:true, windowsHide:true})
  child.on('error', () => console.error(ui('请在浏览器中打开上方 DevFlow 授权页。','Open the DevFlow approval page above in your browser.')))
  child.unref()
}

function abandonedLock(stat) {
  if (Date.now() - stat.mtimeMs > 660000) return true
  const file = path.join(lock,'owner')
  if (!exists(file)) return Date.now() - stat.mtimeMs > 5000
  try {
    const pid = Number(readPrivate(file))
    if (Number.isSafeInteger(pid) && pid > 0) process.kill(pid, 0)
  } catch (error) {
    return error.code === 'ESRCH'
  }
  return false
}

function releaseLock(dir) {
  for (const name of ['display.json','owner']) {
    try { fs.unlinkSync(path.join(dir, name)) } catch (e) { if (e.code !== 'ENOENT') throw e }
  }
  try { fs.rmdirSync(dir) } catch (e) { if (e.code !== 'ENOENT') throw e }
}

function save(token) {
  if (typeof token !== 'string' || !/^tc_agent_[a-zA-Z0-9_-]{32,128}$/.test(token))
    throw Error('DEVFLOW_PAIRING_RESPONSE')
  const temp = managed + '.' + randomUUID()
  fs.writeFileSync(temp, token, privateFile)
  try { fs.renameSync(temp, managed) }
  finally { if (exists(temp)) fs.unlinkSync(temp) }
}

function announce(info, callback) {
  console.error(ui('请在 10 分钟内打开 ' + info.url + ' ，核对设备码 ' + info.code + '，仅授权本人所选项目。',
    'Within 10 minutes, open ' + info.url + ', verify device code ' + info.code + ' and choose the projects to authorize.'))
  if(info.fingerprint)console.error(ui('本机确认公钥指纹：'+info.fingerprint,
    'Native approval public-key fingerprint: '+info.fingerprint))
  callback?.(info)
}

async function enroll({onPrompt, signal, open = openPage, renew = false, nativeSetup = false} = {}) {
  localDirectories()
  const before = credential()
  if (before && !renew) return
  // The launcher and the MCP host may both start the bridge during installation.
  // The first process polls, others observe the result without sharing its secret.
  const started = Date.now()
  let announced = false
  for (;;) {
    if (signal?.aborted) throw Error('DEVFLOW_CANCELLED')
    if (credential() !== before) return
    try {
      fs.mkdirSync(lock, {mode:0o700})
      break
    } catch (e) {
      if (e.code !== 'EEXIST') throw e
    }
    const stat = exists(lock)
    if (!stat) continue
    if (!stat.isDirectory()) throw Error('DEVFLOW_PAIRING_CONFLICT')
    if (abandonedLock(stat)) {
      const abandoned = lock + '.stale-' + randomUUID()
      try { fs.renameSync(lock, abandoned) } catch (e) { if (e.code === 'ENOENT') continue; throw e }
      releaseLock(abandoned)
      continue
    }
    if (!announced && exists(path.join(lock, 'display.json'))) {
      try {
        const info = JSON.parse(readPrivate(path.join(lock, 'display.json')))
        if (typeof info.url === 'string' && info.url.startsWith(base + '/automation?device=')) {
          announce(info, onPrompt)
          announced = true
        }
      } catch { /* The owner is writing or closing its message. */ }
    }
    if (Date.now() - started > 620000) throw Error('DEVFLOW_PAIRING_EXPIRED')
    await wait(600, undefined, {signal})
    if (announced && !exists(lock) && credential() === before) throw Error('DEVFLOW_PAIRING_STOPPED')
  }
  const display = path.join(lock,'display.json')
  try {
    fs.writeFileSync(path.join(lock,'owner'), String(process.pid), privateFile)
    if (credential() !== before) return
    const native_approval_key=nativeSetup?await require('./approval.cjs').enrollmentKey():undefined
    if(nativeSetup&&!native_approval_key)throw Error('DEVFLOW_NATIVE_CONFIRMATION_UNAVAILABLE')
    const grant = await post('start', {client,...(native_approval_key?{native_approval_key}:{})}, signal)
    if (!/^[A-Za-z0-9_-]{20,128}$/.test(grant.id) || !/^[A-Z2-9]{4}-[A-Z2-9]{4}$/.test(grant.user_code)
        || !/^[A-Za-z0-9_-]{32,128}$/.test(grant.device_code)) throw Error('DEVFLOW_PAIRING_RESPONSE')
    const fingerprint=native_approval_key?require('node:crypto').createHash('sha256')
      .update(Buffer.from(native_approval_key,'hex')).digest('hex').slice(0,24):undefined
    const info = {url: base + '/automation?device=' + grant.id, code: grant.user_code, fingerprint}
    fs.writeFileSync(display, JSON.stringify(info), privateFile)
    announce(info, onPrompt)
    open(info.url)
    const interval = Math.max(3000, Math.min(10000, Number(grant.interval || 3) * 1000))
    const deadline = Date.now() + Math.min(600, Number(grant.expires_in)) * 1000
    let failures = 0
    while (Date.now() < deadline) {
      await wait(interval * Math.min(3, 1 + failures), undefined, {signal})
      let result
      try {
        result = await post('poll', {id:grant.id, device_code:grant.device_code}, signal)
        failures = 0
      } catch (e) {
        if (signal?.aborted || ++failures > 4) throw Error('DEVFLOW_PAIRING_NETWORK')
        continue
      }
      if (result.status === 'pending') continue
      if (result.status === 'denied') throw Error('DEVFLOW_PAIRING_DENIED')
      if (result.status === 'expired') break
      if (result.status !== 'connected' || !result.token) throw Error('DEVFLOW_PAIRING_RETRY')
      save(result.token)
      console.error(ui('DevFlow 已完成授权。可在客户端查询我的任务。','DevFlow connected. Ask the client to show your tasks.'))
      return
    }
    throw Error('DEVFLOW_PAIRING_EXPIRED')
  } finally {
    const owner = path.join(lock,'owner')
    if (exists(owner) && readPrivate(owner) === String(process.pid)) releaseLock(lock)
  }
}

module.exports = { credential, setup, enroll, ui }
