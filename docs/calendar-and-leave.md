# 工作日、节假日与团队休假

## 查看日期

在任务表单、筛选、日历或排期里查看日期。「班」标出调休上班，「休」标出休息日。悬停或用键盘聚焦日期可核对当日说明。日期选择不限制周末、假期或已有人休假的日期。节气和纪念日可能恰好在工作日。

- 日期选择器按浏览器或桌面系统的时区显示。节气按太阳视黄经计算发生时刻，再换算为当地日期。同一节气在不同时区可能相差一天。
- 中国大陆使用国务院办公厅公布的放假和调休安排。已收录 [2025 年](https://www.gov.cn/zhengce/zhengceku/202411/content_6986383.htm)、[2026 年](https://www.gov.cn/zhengce/zhengceku/202511/content_7047091.htm) 和 [2027 年](https://www.gov.cn/zhengce/content/202611/content_7085101.htm)。[北京公布的 2027 年日历](https://www.beijing.gov.cn/fuwu/bmfw/sy/jrts/202611/t20261105_4934226.html)可用于复核。上海时区下，2027 年 1 月 31 日和 2 月 14 日为补班，2 月 5 日至 13 日放春节假。
- 其他时区根据时区对应的首个国家或地区读取公共假日、纪念日和周末。一地多时区或同一时区跨国时，这个结果只能作为参考。UTC 等无法确定地区的时区仍显示节气和周末。公司特有假期和突发调休需另行维护。
- 重大日期来自已收录的节日、纪念日、可见项目的里程碑和成员假期。系统不抓取新闻。日期与假期数据在本地计算，无需将项目或人员信息发给外部服务。
- 任务筛选的统计日沿用北京时间，和报告口径一致。截止日期、请休假日期等纯日期保留原值，不随时区偏移。

## 登记和派单

1. 打开「协作 → 团队休假」，点「登记假期」，选择成员、请假或休假、开始和结束日期。单日假期的起止日期相同，备注可留空。
2. 成员可编辑或撤销自己的记录。项目、团队负责人可维护本人管理范围内的成员，组织管理员可维护全组织。只读成员可查看。
3. 同团队或同项目成员均可查看假期类型和日期。同团队即使没有共同项目也能看到。仅有查看权限的人看不到备注。组织管理员和组织只读角色沿用全组织查看范围。
4. 选执行人、改派、派测试工单时可参考假期。系统不屏蔽成员，不自动改派，也不阻止派单。虚拟办公室按当天显示休假状态。
5. 插件可使用 `leave.list` 查询，`leave.members` 取得可维护成员，再使用 `leave.create`、`leave.update` 或 `leave.delete`。修改与撤销须带当前版本。详见[平台操作目录](plugin-frontend-actions.md)。

[登记假期示例](assets/ui/leave-dialog-6082b473a0.webp) · [虚拟办公室中的休假工位](assets/ui/office-scene-953b7e1fdf.webp)

当天有假期的成员仍占一个工位，工牌显示请假或休假。查看历史交接时不套用今天的假期。[办公室所在城市](office-floor.md#部署城市与天气)只影响场景时间、光照与天气，不改变请休假日期。

## 数据维护

- [日历规则](../frontend/src/workCalendar.ts)保存已公布的调休日和补班日。新年度公告发布后，按原格式补充日期、名称和补班日期，同时更新本页链接与[日期测试](../frontend/tests/calendar-events.test.ts)。没有公告的年份只依照常规周末规则和节日名称显示，不推算放假天数。
- [节气与节日计算](../frontend/src/calendarEvents.ts)使用 [Astronomy Engine](https://github.com/cosinekitty/astronomy)、[countries-and-timezones](https://github.com/manuelmhtr/countries-and-timezones) 和 [date-holidays](https://github.com/commenthol/date-holidays) 提供的计算方法和地区数据。节假日数据适用 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。节气可对照香港天文台的 [2027 年节气表](https://www.hko.gov.hk/tc/gts/astron2027/files/2027SolarTerms24.pdf)。
- 数据迁移 [0040](../backend/migrations/versions/0040_leave.py) 复用已有请假时段，补齐类型和版本。没有新增审批流程。
