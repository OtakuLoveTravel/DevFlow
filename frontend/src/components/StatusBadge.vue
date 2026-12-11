<script setup lang="ts">import {statusLabel} from '../domain';defineProps<{status:string}>()</script>
<template><span class="status-badge" :class="status"><i></i>{{statusLabel(status)}}</span></template>
