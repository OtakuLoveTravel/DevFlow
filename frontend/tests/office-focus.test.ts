import {describe, expect, it, vi} from 'vitest'
import {h, reactive} from 'vue'
import {renderToString} from 'vue/server-renderer'
import OfficeFocus from '../src/components/OfficeFocus.vue'
import {useOfficeFocus} from '../src/officeFocus'
import type {OfficeDesk, OfficeTask} from '../src/office'
import {locale} from '../src/i18n'

function task(id:string):OfficeTask {
  return {id, number:'DF-'+id, title:'Title '+id, status:'todo', priority:'P1',
    role:'execute', blocked:false, updated_at:''}
}
function desk():OfficeDesk {
  return {id:'me', name:'Me', complete:false, current:task('1'), queue:[task('2'), task('1'), task('3')],
    waiting:[{...task('4'), role:'review'}]}
}
function setup() {
  const props=reactive({userId:'me', desk:desk() as OfficeDesk|null})
  const open=vi.fn()
  return {props, open, ...useOfficeFocus(props, open)}
}

describe('今日重点',()=>{
  it('从可见任务去重选三项，调序、取消和补位不改变工位队列',()=>{
    const f=setup()
    expect(f.available.value.map(t=>t.id)).toEqual(['1','2','3','4'])
    for(const id of ['unknown','4','4','2','1','3']) f.add(id)
    const order=()=>f.selected.value.map(t=>t.id)
    expect(order()).toEqual(['4','2','1'])
    f.move('4',-1)
    f.move('1',1)
    f.move('2',-1)
    f.move('4',1)
    expect(order()).toEqual(['2','1','4'])
    f.remove('1')
    f.add('3')
    expect(order()).toEqual(['2','4','3'])
    expect(f.props.desk).toEqual(desk())
  })

  it('刷新时读取新标题，撤权后旧按钮无法打开任务或恢复选择',()=>{
    const f=setup()
    f.add('1')
    f.props.desk!.current={...task('1'),title:'Changed'}
    expect(f.selected.value[0].title).toBe('Changed')
    f.openTask('1')
    f.props.desk!.queue=[]
    f.props.desk!.current=null
    f.openTask('1')
    expect(f.open.mock.calls).toEqual([['1']])
    f.props.desk=desk()
    expect(f.selected.value).toEqual([])
  })

  it('账号切换及工位失效清空选择，拒绝其他工位和空身份',()=>{
    const f=setup()
    f.add('2')
    f.props.userId='other'
    f.openTask('2')
    expect(f.open).not.toHaveBeenCalled()
    expect(f.available.value).toEqual([])
    f.props.userId='me'
    expect(f.selected.value).toEqual([])
    f.add('1')
    f.props.desk=null
    f.props.desk=desk()
    expect(f.selected.value).toEqual([])
    f.props.userId=''
    f.props.desk.id=''
    expect(f.available.value).toEqual([])
  })

  it('中英界面隔离他人工位并区分空列表',async()=>{
    const original=locale.value
    const render=(value:OfficeDesk|null)=>renderToString(h(OfficeFocus,{desk:value,userId:'me'}))
    try {
      locale.value='zh-CN'
      expect(await render(desk())).toContain('今日重点')
      expect(await render({...desk(),id:'other'})).not.toContain('Title')
      expect(await render(null)).toContain('工位暂不可用')
      locale.value='en-US'
      expect(await render({...desk(),current:null,queue:[],waiting:[]})).toContain('No visible tasks')
      expect(await render(desk())).toContain('DF-4')
    } finally { locale.value=original }
  })
})
