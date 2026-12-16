import {afterEach,expect,it,vi} from 'vitest'
import {checkSignature,copyInstallText,olderPluginReport,type Plugin} from '../src/pluginInstall'

afterEach(()=>vi.unstubAllGlobals())
it('仅对可确认更旧的连接版本给出换会话提示',()=>{
  expect(olderPluginReport('2.1.3','2.1.4')).toBe(true)
  expect(olderPluginReport('2.0.4','2.1.4')).toBe(true)
  expect(olderPluginReport('2.1.9','2.1.10')).toBe(true)
  for(const report of ['2.1.4','2.10.1','3.0.0','unknown','',undefined,'2.0.3-test'])
    expect(olderPluginReport(report,'2.1.4')).toBe(false)
})
it('签名绑定安装指令、来源和指纹，拒绝指令被替换',async()=>{
  const keys=await crypto.subtle.generateKey('Ed25519',true,['sign','verify']) as CryptoKeyPair
  const key=await crypto.subtle.exportKey('spki',keys.publicKey)
  const fingerprint=Buffer.from(await crypto.subtle.digest('SHA-256',key)).toString('hex')
  const release={client:'codex',url:'https://devflow.test',command:'example'}
  const payload=Buffer.from(JSON.stringify(release))
  const signature=await crypto.subtle.sign('Ed25519',keys.privateKey,payload)
  const item={...release,signature:{algorithm:'Ed25519',public_key:Buffer.from(key).toString('base64'),
    payload:payload.toString('base64'),signature:Buffer.from(signature).toString('base64'),fingerprint}} as Plugin
  expect(await checkSignature(item)).toBe(true)
  await expect(checkSignature({...item,command:'modified'})).rejects.toThrow()
  await expect(checkSignature({...item,signature:{...item.signature,fingerprint:'c'.repeat(64)}})).rejects.toThrow()
  vi.stubGlobal('crypto',{})
  expect(await checkSignature(item)).toBe(false)
})
it('内网浏览器不支持剪贴板时使用临时文本框，失败时清理并提示手动复制',async()=>{
  const area={style:{},select:vi.fn(),remove:vi.fn(),value:''}
  const write=vi.fn().mockReturnValueOnce(true).mockReturnValueOnce(false)
  vi.stubGlobal('navigator',{})
  vi.stubGlobal('HTMLElement',class {})
  vi.stubGlobal('document',{createElement:()=>area,body:{append:vi.fn()},execCommand:write})
  expect(await copyInstallText('prompt')).toBe(true)
  expect(area.value).toBe('prompt')
  expect(await copyInstallText('command')).toBe(false)
  expect(area.remove).toHaveBeenCalledTimes(2)
})
