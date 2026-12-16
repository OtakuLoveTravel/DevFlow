import {it,expect} from 'vitest'
import {h} from 'vue'
import {renderToString} from 'vue/server-renderer'
import {deskMood,moodLabel} from '../src/officeMood'
import type {OfficeDesk,OfficeTask} from '../src/office'
import OfficePortrait from '../src/components/OfficePortrait.vue'

const desk:OfficeDesk={id:'1',name:'A',complete:true,current:null,queue:[],waiting:[]}
const job:OfficeTask={id:'j',number:'1',title:'Work',status:'in_progress',priority:'P1',role:'execute',blocked:false,updated_at:''}
it('按可见任务和并行量选择表情，未知状态不推断摸鱼',()=>{
 expect(deskMood(desk)).toBe('idle')
 expect(deskMood({...desk,complete:false})).toBe('normal')
 expect(deskMood({...desk,current:job})).toBe('normal')
 expect(deskMood({...desk,waiting:[job]})).toBe('thinking')
 expect(deskMood({...desk,current:job,parallel:[job]})).toBe('smoking')
 expect(deskMood({...desk,current:job,queue:[job,job,job]})).toBe('smoking')
 expect(deskMood({...desk,current:{...job,blocked:true},parallel:[job]})).toBe('frustrated')
 expect(moodLabel('idle',false)).toBe('摸鱼中')
})
it.each(['studio','pixel','initial'] as const)('离席时 %s 保留工位且隐藏表情',async portrait=>{
 for(const mood of ['idle','thinking','frustrated','smoking'] as const){
  const props={uid:'d',theme:'mint' as const,name:'A',portrait,working:true,mood}
  expect(await renderToString(h(OfficePortrait,props))).toContain('class="effect"')
  const away=await renderToString(h(OfficePortrait,{...props,away:true}))
  expect(away).not.toContain('class="effect"')
  expect(away).not.toContain('class="person"')
 }
})
