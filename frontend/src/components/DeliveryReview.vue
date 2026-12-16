<script setup lang="ts">
import {t} from '../i18n'
import type {Row} from '../domain'

defineProps<{delivery:Row}>()
</script>

<template>
  <div class="delivery-review">
    <p><b>{{ t('交付审校（执行方自述）') }}</b>　{{ delivery.delivery_review?.trim() || t('未记录') }}</p>
    <div v-if="delivery.delivery_review_hints?.length" class="hints">
      <b>{{ t('待核对 · 自动提示') }}</b>
      <ul>
        <li v-for="hint in delivery.delivery_review_hints" :key="hint">{{ t(hint) }}</li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.delivery-review{margin:8px 0;font-size:12px;line-height:1.6;overflow-wrap:anywhere}
p{margin:0;white-space:pre-wrap;color:#465e55}
.hints{margin-top:5px;border-left:3px solid #edbb75;padding:5px 10px;color:#87470b;background:#fff8ec}
ul{margin:0;padding-left:18px}
</style>
