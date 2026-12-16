<script setup lang="ts">
import FeatureWorkspace from './FeatureWorkspace.vue'
import {useWorkspace} from '../stores/workspace'
import PersonalPlan from './PersonalPlan.vue'
const store=useWorkspace()
</script>
<template>
<FeatureWorkspace :page="2">
<PersonalPlan class="daily-tools" v-if="store.user" :key="store.user.id"/>
</FeatureWorkspace>
</template>

<style scoped>
.daily-tools.personal-plan{width:100%;margin:0;max-width:none}
</style>
