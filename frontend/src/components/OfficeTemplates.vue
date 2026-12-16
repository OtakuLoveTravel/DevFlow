<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { locale } from '../i18n'
import { officeTemplates, previewTemplate, roleNames, type TemplateRole } from '../officeTemplates'

const index = ref(0)
const covered = ref<TemplateRole[]>([])
watch(index, () => { covered.value = [] })
const scene = computed(() => officeTemplates[index.value])
const plan = computed(() => previewTemplate(scene.value, covered.value))
const names = computed(() => new Map(scene.value.steps.map(s => [s.id, s.name[locale.value]])))
const copy = computed(() => locale.value === 'en-US' ? {
  title: 'Scenario templates', note: 'Preview only. No data saved, no tasks dispatched and no permissions granted.',
  roles: 'Select roles to simulate assigned owners', missing: 'Owners needed', complete: 'All roles covered in this simulation',
  stage: 'Stage', after: 'Requires', parallel: 'Can run in parallel'
} : {
  title: '场景模板', note: '仅预演，不保存、不派发、不授权。',
  roles: '勾选岗位，模拟已有责任人', missing: '待指定责任人', complete: '模拟中所有岗位均已有责任人',
  stage: '阶段', after: '前置步骤', parallel: '可并行'
})
</script>

<template>
  <section class="templates" :aria-label="copy.title">
    <header>
      <label>
        <strong>{{ copy.title }}</strong>
        <select v-model="index">
          <option v-for="(item, i) in officeTemplates" :key="item.id" :value="i">{{ item.name[locale] }}</option>
        </select>
      </label>
      <b>v{{ plan.version }}</b>
    </header>
    <p>{{ copy.note }}</p>
    <fieldset>
      <legend>{{ copy.roles }}</legend>
      <label v-for="role in plan.roles" :key="role">
        <input type="checkbox" v-model="covered" :value="role">
        {{ roleNames[role][locale] }}
      </label>
    </fieldset>
    <p role="status">
      <template v-if="plan.missing.length">
        {{ copy.missing }} · {{ plan.missing.map(role => roleNames[role][locale]).join(locale === 'zh-CN' ? '、' : ', ') }}
      </template>
      <template v-else>{{ copy.complete }}</template>
    </p>
    <div v-for="(stage, i) in plan.stages" :key="i" class="stage">
      <strong>{{ copy.stage }} {{ i + 1 }}</strong>
      <small v-if="stage.length > 1"> · {{ copy.parallel }}</small>
      <ul>
        <li v-for="step in stage" :key="step.id">
          <strong>{{ step.name[locale] }}</strong>
          <span>{{ roleNames[step.role][locale] }}</span>
          <small v-if="step.after.length">{{ copy.after }} · {{ step.after.map(id => names.get(id)).join(' + ') }}</small>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.templates { min-width: 0; font-size: 14px; line-height: 1.55; overflow-wrap: anywhere; }
header, label { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
select { max-width: 100%; padding: 6px 10px; border: 1px solid var(--el-border-color, #ccd5df); border-radius: 6px; color: inherit; background: var(--el-bg-color, white); font: inherit; }
b, span { color: #166553; }
fieldset { margin: 0; min-width: 0; border: 1px solid var(--el-border-color, #ccd5df); border-radius: 6px; }
fieldset label { display: inline-flex; margin-right: 12px; cursor: pointer; }
p { margin: 10px 0; }
.stage { padding: 4px 0 8px; }
ul { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 180px), 1fr)); gap: 8px; padding: 0; margin: 5px 0 0; list-style: none; }
li { display: grid; gap: 3px; padding: 10px 12px; background: var(--el-fill-color-light, #f4f7fb); border-radius: 6px; }
small { font-size: 13px; color:#667772; }
</style>
