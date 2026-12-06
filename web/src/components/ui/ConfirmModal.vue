<script setup lang="ts">
import { ref, watch } from "vue";
import { AlertTriangle, ShieldQuestion } from "lucide-vue-next";
import { useUi } from "../../stores/ui";
import ModalDialog from "./ModalDialog.vue";

const ui = useUi();
const modalRef = ref<InstanceType<typeof ModalDialog> | null>(null);

watch(
  () => ui.activeConfirm,
  (active) => {
    if (active) {
      modalRef.value?.focusInitial();
    }
  },
  { flush: "post" },
);
</script>

<template>
  <ModalDialog
    ref="modalRef"
    :open="Boolean(ui.activeConfirm)"
    variant="center"
    aria-labelledby="m3-confirm-title"
    :aria-describedby="ui.activeConfirm?.description ? 'm3-confirm-desc' : undefined"
    @close="ui.resolveConfirm(false)"
  >
    <div
      v-if="ui.activeConfirm"
      class="w-full rounded-[28px] bg-surface-high p-6 text-on-surface shadow-m3-4"
    >
      <div class="flex flex-col items-center text-center">
        <div
          class="mb-4 flex h-12 w-12 items-center justify-center rounded-[16px]"
          :class="
            ui.activeConfirm.tone === 'danger'
              ? 'bg-error-container text-on-error-container'
              : 'bg-primary-container text-on-primary-container'
          "
        >
          <AlertTriangle v-if="ui.activeConfirm.tone === 'danger'" class="h-5 w-5" />
          <ShieldQuestion v-else class="h-5 w-5" />
        </div>

        <h3 id="m3-confirm-title" class="md-headline-sm text-on-surface">
          {{ ui.activeConfirm.title }}
        </h3>
        <p
          v-if="ui.activeConfirm.description"
          id="m3-confirm-desc"
          class="md-body-md mt-2.5 text-on-surface-variant"
        >
          {{ ui.activeConfirm.description }}
        </p>
      </div>

      <div class="mt-6 flex items-center justify-end gap-2">
        <button
          type="button"
          data-modal-initial-focus
          class="md-btn-text"
          @click="ui.resolveConfirm(false)"
        >
          {{ ui.activeConfirm.cancelText || "取消" }}
        </button>
        <button
          type="button"
          :class="
            ui.activeConfirm.tone === 'danger' ? 'md-btn-danger-filled' : 'md-btn-filled'
          "
          @click="ui.resolveConfirm(true)"
        >
          {{ ui.activeConfirm.confirmText || "确认" }}
        </button>
      </div>
    </div>
  </ModalDialog>
</template>
