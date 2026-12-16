import { defineAsyncComponent, type App } from 'vue'
import {
  ElAlert, ElButton, ElCheckbox, ElCheckboxGroup, ElDescriptions,
  ElDescriptionsItem, ElDialog, ElDrawer, ElDropdown, ElDropdownItem, ElDropdownMenu,
  ElEmpty, ElForm, ElFormItem, ElIcon, ElImage, ElInput, ElInputNumber, ElLoading,
  ElOption, ElPagination, ElPopover, ElProgress, ElRadioButton, ElRadioGroup, ElSelect,
  ElSkeleton, ElSlider, ElSwitch, ElTabPane, ElTable, ElTableColumn, ElTabs, ElTag,
  ElTimeline, ElTimelineItem, ElTooltip,
} from 'element-plus'

// 仅向浏览器发送页面实际用到的组件。新增 el-* 模板标签时由测试核对。
export const components = {
  ElDatePicker: defineAsyncComponent(() => import('element-plus/es/components/date-picker/index.mjs').then(m=>m.ElDatePicker)),
  ElTimePicker: defineAsyncComponent(() => import('element-plus/es/components/time-picker/index.mjs').then(m=>m.ElTimePicker)),
  ElAlert, ElButton, ElCheckbox, ElCheckboxGroup, ElDescriptions,
  ElDescriptionsItem, ElDialog, ElDrawer, ElDropdown, ElDropdownItem, ElDropdownMenu,
  ElEmpty, ElForm, ElFormItem, ElIcon, ElImage, ElInput, ElInputNumber, ElOption,
  ElPagination, ElPopover, ElProgress, ElRadioButton, ElRadioGroup, ElSelect,
  ElSkeleton, ElSlider, ElSwitch, ElTabPane, ElTable, ElTableColumn, ElTabs, ElTag,
  ElTimeline, ElTimelineItem, ElTooltip,
}

export function registerComponents(app: App) {
  for (const [name, component] of Object.entries(components)) app.component(name, component)
  app.use(ElLoading)
}
