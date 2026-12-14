function hex(bytes: Uint8Array) {
 return Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('')
}

/** 内网 HTTP 可能只提供 getRandomValues，同样生成随机 UUID v4。 */
export function newRequestId(): string {
 const source=globalThis.crypto
 if(typeof source?.randomUUID==='function')return source.randomUUID()
 if(typeof source?.getRandomValues!=='function')throw new Error('当前浏览器无法生成请求编号，请使用新版浏览器或 HTTPS 访问')
 const bytes=source.getRandomValues(new Uint8Array(16))
 bytes[6]=(bytes[6]&0x0f)|0x40
 bytes[8]=(bytes[8]&0x3f)|0x80
 const id=hex(bytes)
 return [id.slice(0,8),id.slice(8,12),id.slice(12,16),id.slice(16,20),id.slice(20)].join('-')
}

/** 仅缺少原生接口时加载 SHA-256，避免退化为仅凭文件名和大小去重。 */
export async function sha256Hex(content: ArrayBuffer): Promise<string> {
 const subtle=globalThis.crypto?.subtle
 if(typeof subtle?.digest==='function')return hex(new Uint8Array(await subtle.digest('SHA-256',content)))
 const {sha256}=await import('@noble/hashes/sha2.js')
 return hex(sha256(new Uint8Array(content)))
}
