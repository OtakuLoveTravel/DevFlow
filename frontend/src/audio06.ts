// Speech is downmixed locally only after an explicit click. Original files are never uploaded.
export function monoWav(samples:Float32Array) {
  const data=new ArrayBuffer(44+samples.length*2),view=new DataView(data)
  const label=(pos:number,s:string)=>Array.from(s).forEach((c,i)=>view.setUint8(pos+i,c.charCodeAt(0)))
  label(0,'RIFF')
  view.setUint32(4,data.byteLength-8,true)
  label(8,'WAVEfmt ')
  view.setUint32(16,16,true)
  view.setUint16(20,1,true)
  view.setUint16(22,1,true)
  view.setUint32(24,16000,true)
  view.setUint32(28,32000,true)
  view.setUint16(32,2,true)
  view.setUint16(34,16,true)
  label(36,'data')
  view.setUint32(40,data.byteLength-44,true)
  samples.forEach((v,i)=>view.setInt16(44+i*2,Math.max(-32768,Math.min(32767,Math.round(v*32768))),true))
  return new Blob([data],{type:'audio/wav'})
}

export async function encodeRecording(file:File){
  if(file.size>10*1024*1024)throw Error('size')
  const audio=await new OfflineAudioContext(1,1,16000).decodeAudioData(await file.arrayBuffer())
  if(audio.duration>300||!audio.length)throw Error('duration')
  const context=new OfflineAudioContext(1,audio.length,16000)
  const source=context.createBufferSource()
  source.buffer=audio
  source.connect(context.destination)
  source.start()
  return monoWav((await context.startRendering()).getChannelData(0))
}
