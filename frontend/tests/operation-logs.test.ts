import {afterEach,expect,it} from 'vitest'
import {locale,t} from '../src/i18n'
import {actionLabel} from '../src/operationLogs'

afterEach(()=>{locale.value='zh-CN'})
it('日志界面和操作名称随语言切换，未知操作保留原始代码',()=>{
 expect(actionLabel('task.resume')).toBe('恢复暂停的任务')
 locale.value='en-US'
 expect(t('系统操作日志')).toBe('System activity log')
 expect(t('共 {count} 条日志',{count:8})).toBe('8 log entries')
 expect(actionLabel('task.resume')).toBe('Resume task')
 expect(actionLabel('retention.update')).toBe('Change retention policy')
 expect(actionLabel('legacy.import')).toBe('legacy.import')
})
