<script setup lang="ts">
import {fmtDate} from '../domain'
import { tr,label,type Snapshot } from '../execution05'
defineProps<{ accepted?:boolean; handoff:{snapshot:Snapshot|null;blockers:string[];history?:Snapshot[]} }>()
</script>
<template>
  <details :open="!accepted&&!!handoff.snapshot&&!['received','aborted'].includes(handoff.snapshot.state)">
    <summary>{{handoff.snapshot?tr('查看交接内容','Handoff details'):tr('如何交接','How to hand off')}}</summary>
    <template v-if="handoff.snapshot">
      <strong>{{ label(handoff.snapshot.state) }} · v{{ handoff.snapshot.version }}</strong>
      <p v-if="!accepted && !['received','aborted'].includes(handoff.snapshot.state) && handoff.blockers.length">{{ handoff.blockers.map(label).join(' · ') }}</p>
      <dl><template v-for="(v,k) in handoff.snapshot.evidence" :key="k">
        <dt>{{label(k==='materials'?'materials_ref':String(k))}}</dt><dd>{{v}}</dd>
      </template></dl>
    </template>

    <details v-if="handoff.history?.length">
      <summary>{{tr('以往交接','Prior handoffs')}} ({{handoff.history.length}})</summary>
      <details v-for="entry in handoff.history" :key="entry.handoff_id">
        <summary>v{{entry.version}} · {{label(entry.state)}} · {{fmtDate(entry.created_at)}}</summary>
        <dl><template v-for="(v,k) in entry.evidence" :key="k">
          <dt>{{label(k==='materials'?'materials_ref':String(k))}}</dt><dd>{{v}}</dd>
        </template></dl>
      </details>
    </details>
    <template v-if="!accepted && handoff.snapshot?.state!=='received'">
      <p>{{ tr('原端用 save_handoff 保存公开证据。停机、核对工作区干净且已同步后，用 confirm_handoff_stop 释放。接收端核对项目和提交，用 receive_handoff 领取。只读端请人工交接。','Use save_handoff to record public evidence. After shutdown, verify a clean, synced workspace before confirm_handoff_stop. Verify the project and commit before receive_handoff. Read-only clients require a manual transfer.') }}</p>
    </template>
  </details>
</template>
<style scoped>summary{cursor:pointer;color:var(--muted);padding:5px 0}details details{margin-left:1em}dl{display:grid;grid-template-columns:auto 1fr;gap:5px 14px}dd{margin:0;overflow-wrap:anywhere}dt{color:#566968}</style>
