<script setup lang="ts">
import { tr,label,type Snapshot } from '../execution05'
defineProps<{ accepted?:boolean; handoff:{snapshot:Snapshot|null;blockers:string[]} }>()
</script>
<template>
  <section>
    <h3>{{ tr('交接证据','Handoff evidence') }}</h3>
    <template v-if="handoff.snapshot">
      <strong>{{ label(handoff.snapshot.state) }} · v{{ handoff.snapshot.version }}</strong>
      <p v-if="!accepted && !['received','aborted'].includes(handoff.snapshot.state) && handoff.blockers.length">{{ handoff.blockers.map(label).join(' · ') }}</p>
      <dl><template v-for="(v,k) in handoff.snapshot.evidence" :key="k">
        <dt>{{label(k==='materials'?'materials_ref':String(k))}}</dt><dd>{{v}}</dd>
      </template></dl>
    </template>
    <p v-else>{{ tr('尚未保存交接记录。','No handoff saved.') }}</p>
    <p v-if="!accepted && handoff.snapshot?.state!=='received'">{{ tr('原端用 save_handoff 保存公开证据，停机并推送后用 confirm_handoff_stop 释放。接收端核对提交和项目，再用 receive_handoff 领取。只读端请人工交接。','Save public evidence with save_handoff. Stop and push before confirm_handoff_stop. Check the commit and project before receive_handoff. Use manual transfer on read-only clients.') }}</p>
  </section>
</template>
<style scoped>dl{display:grid;grid-template-columns:auto 1fr;gap:5px 14px}dd{margin:0;overflow-wrap:anywhere}dt{color:#566968}</style>
