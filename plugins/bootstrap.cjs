// A self-contained release. Only unpack server-selected, hash-verified assets.
'use strict'
const fs = require('node:fs')
const path = require('node:path')
const {spawnSync} = require('node:child_process')
const contents = __DEVFLOW_PACKAGE__
// The outer command authenticates this script by its exact SHA-256. Verify all
// embedded files before the first package script is started, including install.cjs.
const crypto = require('node:crypto')
const digest = data => crypto.createHash('sha256').update(data).digest('hex')
const certificate = 'devflow-signature.json'
const proof = JSON.parse(contents[certificate])
const der = Buffer.from(proof.public_key,'base64')
const key = crypto.createPublicKey({key:der, format:'der', type:'spki'})
const payload = Buffer.from(proof.payload,'base64')
const pin = process.env.DEVFLOW_SIGNING_FINGERPRINT
if (proof.algorithm !== 'Ed25519' || key.asymmetricKeyType !== 'ed25519' ||
    digest(der) !== proof.fingerprint || (pin && proof.fingerprint !== pin) ||
    !crypto.verify(null,payload,key,Buffer.from(proof.signature,'base64')))
  throw Error('Invalid DevFlow release signature')
const release = JSON.parse(payload)
if (release.format !== 'devflow-files-v1' ||
    Object.keys(contents).length !== Object.keys(release.files).length + 1 ||
    !Object.hasOwn(release.files,'install.cjs') ||
    Object.entries(release.files).some(([name,hash]) => digest(contents[name]) !== hash))
  throw Error('Invalid DevFlow package contents')
const stage = fs.mkdtempSync(path.join(require('node:os').tmpdir(), 'devflow-setup-'))
try {
  for (const [name, data] of Object.entries(contents)) {
    if (!/^[.a-zA-Z0-9_/-]+$/.test(name) || name.startsWith('/') || name.split('/').includes('..'))
      throw Error('Invalid package path')
    const file = path.join(stage, name)
    fs.mkdirSync(path.dirname(file), {recursive:true,mode:0o700})
    fs.writeFileSync(file, data, {flag:'wx',mode:0o600})
  }
  const result = spawnSync(process.execPath,[path.join(stage,'install.cjs')],{cwd:stage, stdio:'inherit'})
  process.exitCode = result.status ?? 1
} finally {
  fs.rmSync(stage, {recursive:true,force:true})
}
