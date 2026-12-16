// Offline verifier for a package downloaded separately, including Claude Desktop .mcpb.
'use strict'
const fs = require('node:fs')
const crypto = require('node:crypto')
const digest = data => crypto.createHash('sha256').update(data).digest('hex')
const [artifact, certificate, expectedFingerprint, expectedOrigin, expectedVersion] = process.argv.slice(2)
try {
  const proof = JSON.parse(fs.readFileSync(certificate, 'utf8'))
  const der = Buffer.from(proof.public_key,'base64')
  const key = crypto.createPublicKey({key:der, format:'der', type:'spki'})
  const message = Buffer.from(proof.payload,'base64')
  if (proof.algorithm !== 'Ed25519' || key.asymmetricKeyType !== 'ed25519' ||
      digest(der) !== expectedFingerprint || proof.fingerprint !== expectedFingerprint ||
      !crypto.verify(null,message,key,Buffer.from(proof.signature,'base64')))
    throw Error()
  const release = JSON.parse(message)
  const suffix = release.name === 'workbench.vsix' ? 'codebuddy-ide/workbench.vsix' : release.name
  if (!['claude.mcpb','codex.zip','codebuddy.zip','codebuddy-ide.zip','cursor.zip','workbench.vsix'].includes(release.name) ||
      release.url !== expectedOrigin + '/agent-subscription/plugins/' + suffix ||
      release.version !== expectedVersion || release.sha256 !== digest(fs.readFileSync(artifact)))
    throw Error()
  console.log('DevFlow 已验签：' + release.name + ' ' + release.version + ' ' + expectedOrigin)
} catch {
  console.error('验签失败，请检查安装包、签名、公钥指纹、平台来源和版本。')
  process.exitCode = 1
}
