<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { Check, Monitor, Moon, Palette, Sun } from "lucide-vue-next";
import { COLOR_SEED_OPTIONS, useUi, type ThemePreference } from "../../stores/ui";

withDefaults(
  defineProps<{
    align?: "left" | "right" | "top-left";
    compact?: boolean;
  }>(),
  {
    align: "right",
    compact: false,
  },
);

const ui = useUi();
const open = ref(false);
const rootRef = ref<HTMLElement | null>(null);

const modeOptions: Array<{ id: ThemePreference; label: string; icon: typeof Sun }> = [
  { id: "light", label: "浅色", icon: Sun },
  { id: "dark", label: "深色", icon: Moon },
  { id: "system", label: "跟随系统", icon: Monitor },
];

function onDocumentClick(event: MouseEvent) {
  if (open.value && rootRef.value && !rootRef.value.contains(event.target as Node)) {
    open.value = false;
  }
}

function onKeydown(event: KeyboardEvent) {
  if (open.value && event.key === "Escape") {
    open.value = false;
  }
}

onMounted(() => {
  document.addEventListener("click", onDocumentClick);
  window.addEventListener("keydown", onKeydown);
});

onUnmounted(() => {
  document.removeEventListener("click", onDocumentClick);
  window.removeEventListener("keydown", onKeydown);
});
</script>

<template>
  <div ref="rootRef" class="relative">
    <button
      type="button"
      class="md-icon-btn"
      :class="open ? 'bg-secondary-container text-on-secondary-container' : ''"
      aria-label="外观与配色主题"
      :aria-expanded="open"
      title="外观与配色主题"
      @click="open = !open"
    >
      <Sun v-if="ui.themePreference === 'light'" class="h-[18px] w-[18px]" />
      <Moon v-else-if="ui.themePreference === 'dark'" class="h-[18px] w-[18px]" />
      <Palette v-else class="h-[18px] w-[18px]" />
    </button>

    <Transition name="m3-dialog">
      <div
        v-if="open"
        class="absolute z-50 w-64 rounded-[22px] border border-outline-variant/60 bg-surface-high p-3.5 text-on-surface shadow-m3-3"
        :class="
          align === 'top-left'
            ? 'bottom-0 left-12'
            : align === 'left'
              ? 'left-0 top-11'
              : 'right-0 top-11'
        "
        role="dialog"
        aria-label="外观与主题设置"
      >
        <div class="mb-2.5 flex items-center justify-between px-1">
          <span class="md-label-md text-on-surface-variant">外观模式</span>
          <span class="text-[11px] text-on-surface-variant">Material 3</span>
        </div>

        <div class="md-connected-group grid w-full grid-cols-3 bg-surface-container">
          <button
            v-for="mode in modeOptions"
            :key="mode.id"
            type="button"
            class="md-connected-item justify-center px-2 py-1.5 text-[11.5px]"
            :class="ui.themePreference === mode.id ? 'md-connected-item-active' : ''"
            @click="ui.setTheme(mode.id)"
          >
            <component :is="mode.icon" class="h-3.5 w-3.5 shrink-0" />
            <span>{{ mode.id === "system" ? "自动" : mode.label }}</span>
          </button>
        </div>

        <div class="mt-3.5 mb-2 px-1">
          <span class="md-label-md text-on-surface-variant">动态色彩种子</span>
        </div>

        <div class="space-y-1">
          <button
            v-for="seed in COLOR_SEED_OPTIONS"
            :key="seed.id"
            type="button"
            class="flex w-full items-center gap-2.5 rounded-[14px] px-2.5 py-2 text-left transition-colors"
            :class="
              ui.colorSeed === seed.id
                ? 'bg-secondary-container text-on-secondary-container'
                : 'hover:bg-on-surface/[0.06]'
            "
            @click="ui.setColorSeed(seed.id)"
          >
            <span
              class="relative flex h-6 w-6 shrink-0 items-center justify-center overflow-hidden rounded-full border border-outline-variant/60"
              :style="{ backgroundColor: seed.containerSwatch }"
            >
              <span
                class="h-3 w-3 rounded-full"
                :style="{ backgroundColor: seed.swatch }"
              />
            </span>
            <div class="min-w-0 flex-1">
              <div class="text-[12.5px] font-semibold leading-tight">{{ seed.label }}</div>
              <div class="truncate text-[10.5px] opacity-75">{{ seed.description }}</div>
            </div>
            <Check v-if="ui.colorSeed === seed.id" class="h-4 w-4 shrink-0 text-primary" />
          </button>
        </div>
      </div>
    </Transition>
  </div>
</template>
