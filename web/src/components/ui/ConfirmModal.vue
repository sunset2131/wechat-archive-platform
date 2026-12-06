<script setup lang="ts">
import { onMounted, onUnmounted } from "vue";
import { AlertTriangle, ShieldQuestion } from "lucide-vue-next";
import { useUi } from "../../stores/ui";

const ui = useUi();

function onKeydown(event: KeyboardEvent) {
  if (!ui.activeConfirm) return;
  if (event.key === "Escape") {
    event.preventDefault();
    ui.resolveConfirm(false);
  }
}

onMounted(() => window.addEventListener("keydown", onKeydown));
onUnmounted(() => window.removeEventListener("keydown", onKeydown));
</script>

<template>
  <Transition name="fade">
    <div
      v-if="ui.activeConfirm"
      class="fixed inset-0 z-[80] flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      @click.self="ui.resolveConfirm(false)"
    >
      <div class="w-full max-w-md rounded-2xl border border-line bg-elevated p-5 shadow-modal">
        <div class="flex items-start gap-3">
          <div
            class="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border"
            :class="
              ui.activeConfirm.tone === 'danger'
                ? 'border-danger/25 bg-danger/10 text-danger'
                : 'border-accent/25 bg-accent/10 text-accent'
            "
          >
            <AlertTriangle v-if="ui.activeConfirm.tone === 'danger'" class="h-4 w-4" />
            <ShieldQuestion v-else class="h-4 w-4" />
          </div>
          <div class="min-w-0 flex-1">
            <h3 class="text-sm font-semibold text-ink">{{ ui.activeConfirm.title }}</h3>
            <p v-if="ui.activeConfirm.description" class="mt-1.5 text-xs leading-relaxed text-ink-2">
              {{ ui.activeConfirm.description }}
            </p>
          </div>
        </div>
        <div class="mt-5 flex justify-end gap-2">
          <button type="button" class="wa-btn" @click="ui.resolveConfirm(false)">
            {{ ui.activeConfirm.cancelText || "取消" }}
          </button>
          <button
            type="button"
            :class="ui.activeConfirm.tone === 'danger' ? 'wa-btn-danger' : 'wa-btn-primary'"
            @click="ui.resolveConfirm(true)"
          >
            {{ ui.activeConfirm.confirmText || "确认" }}
          </button>
        </div>
      </div>
    </div>
  </Transition>
</template>
