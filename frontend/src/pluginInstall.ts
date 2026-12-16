export const pluginNames = {
  codex: 'Codex', claude: 'Claude Desktop',
  'codebuddy-ide': 'CodeBuddy IDE', codebuddy: 'CodeBuddy Code CLI', cursor: 'Cursor'
} as const
export type PluginClient = keyof typeof pluginNames
export const knownClient = (value:unknown): value is PluginClient =>
  typeof value === 'string' && Object.hasOwn(pluginNames, value)

// A device reports the version of its running bridge, which may predate an update.
export function olderPluginReport(reported:unknown, available:string) {
  const release=/^\d{1,8}\.\d{1,8}\.\d{1,8}$/
  if(typeof reported!=='string'||!release.test(reported)||!release.test(available))return false
  const actual=reported.split('.').map(Number), latest=available.split('.').map(Number)
  for(let i=0;i<3;i++)if(actual[i]!==latest[i])return actual[i]<latest[i]
  return false
}

export type Plugin = {
  publisher?:string; supported_os?:string[]; minimum_service_version?:string
  sidecar?:{url:string;name:string;version:string;sha256:string;signature:Plugin['signature']}
  client:PluginClient; name:string; url:string; sha256:string; version:string
  signature_url:string; signature:{algorithm:string;fingerprint:string;public_key:string;payload:string;signature:string}
  subscription_url:string; prompt:string; command:string; windows_command:string
}

export function verifyManifest(data:{base_url:string; plugins:Plugin[]},origin:string) {
  if (data.base_url.replace(/\/$/,'') !== origin || !Array.isArray(data.plugins)) throw Error()
  const plugins = new Map<PluginClient, Plugin>()
  for (const item of data.plugins) {
    const client = item.client
    if (!knownClient(client) || plugins.has(client)) throw Error()
    const file = client==='claude'?'claude.mcpb':client+'.zip'
    const root=origin+'/agent-subscription/plugins/'+client+'/'
    if (item.url !== origin+'/agent-subscription/plugins/'+file ||
        item.subscription_url!==root+'SKILL.md' || item.signature_url!==root+'signature.json' ||
        item.signature?.algorithm!=='Ed25519' || !/^[0-9a-f]{64}$/.test(item.signature.fingerprint) ||
        !/^[a-f0-9]{64}$/i.test(item.sha256) || !item.version ||
        (client!=='claude' && [item.command,item.windows_command,item.prompt].some(s=>typeof s!=='string'||!s.trim()))) throw Error()
    if(item.sidecar){
      const sidecar=item.sidecar
      if(client!=='codebuddy-ide'||sidecar.name!=='workbench.vsix'||sidecar.url!==root+'workbench.vsix'||
         sidecar.signature?.algorithm!=='Ed25519'||sidecar.signature.fingerprint!==item.signature.fingerprint||
         !sidecar.version||!/^[0-9a-f]{64}$/.test(sidecar.sha256))throw Error()
    }
    plugins.set(client,item)
  }
  return plugins
}

export async function copyInstallText(text:string) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const area=document.createElement('textarea')
    area.value=text
    area.readOnly=true
    area.style.cssText='position:fixed;opacity:0;top:0;left:0'
    const previous=document.activeElement
    document.body.append(area)
    try {
      area.select()
      return document.execCommand('copy')
    } catch {return false}
    finally {
      area.remove()
      if(previous instanceof HTMLElement)previous.focus()
    }
  }
}

function bytes(encoded:string){
  return Uint8Array.from(atob(encoded),char=>char.charCodeAt(0))
}

// A valid signature proves consistency only. The operator still needs a trusted fingerprint.
function canonical(value:unknown):string{
  return JSON.stringify(value,(_,entry)=>entry && typeof entry==='object' && !Array.isArray(entry)?
    Object.fromEntries(Object.keys(entry).sort().map(key=>[key,entry[key]])):entry)
}
export async function checkSignature(plugin:Plugin|NonNullable<Plugin['sidecar']>){
  if(!globalThis.crypto?.subtle)return false
  const {signature,...release}=plugin
  const key=bytes(signature.public_key)
  const payload=bytes(signature.payload)
  const sha=await crypto.subtle.digest('SHA-256',key)
  const fingerprint=Array.from(new Uint8Array(sha),n=>n.toString(16).padStart(2,'0')).join('')
  const signed=JSON.parse(new TextDecoder().decode(payload))
  if(signature.fingerprint!==fingerprint || canonical(signed)!==canonical(release))throw Error()
  try{
    const verifier=await crypto.subtle.importKey('spki',key,'Ed25519',false,['verify'])
    if(!await crypto.subtle.verify('Ed25519',verifier,bytes(signature.signature),payload))throw Error()
    return true
  }catch(e){
    if((e as Error).name==='NotSupportedError')return false
    throw e
  }
}
