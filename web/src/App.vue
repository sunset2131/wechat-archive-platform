<script setup lang="ts">
import { RouterView } from "vue-router";
import { useAuth } from "./stores/auth";
import ToastHost from "./components/ui/ToastHost.vue";
import ConfirmModal from "./components/ui/ConfirmModal.vue";
import CommandPalette from "./components/ui/CommandPalette.vue";

const auth = useAuth();
</script>

<template>
  <RouterView />
  <ToastHost />
  <ConfirmModal />
  <CommandPalette v-if="auth.user" />
</template>
