<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  ImageOff,
  RefreshCw,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-vue-next";
import StatusPill from "./ui/StatusPill.vue";
import { formatByteSize, type LightboxImageItem } from "../media";
import { formatAbsolute } from "../time";

const props = defineProps<{
  open: boolean;
  items: LightboxImageItem[];
  activeKey: string | null;
  timezone?: string;
}>();

const emit = defineEmits<{
  close: [];
  select: [key: string];
}>();

const dialogRef = ref<HTMLElement | null>(null);
const closeBtnRef = ref<HTMLButtonElement | null>(null);
const zoom = ref(1);
const loadState = ref<"loading" | "loaded" | "error">("loading");
const retryCount = ref(0);

let previousFocus: HTMLElement | null = null;
let previousOverflow = "";

const activeIndex = computed(() => {
  if (!props.activeKey || !props.items.length) return -1;
  return props.items.findIndex((item) => item.key === props.activeKey);
});

const activeItem = computed<LightboxImageItem | null>(() => {
  if (activeIndex.value < 0) return null;
  return props.items[activeIndex.value] || null;
});

const hasPrev = computed(() => activeIndex.value > 0);
const hasNext = computed(() => activeIndex.value >= 0 && activeIndex.value < props.items.length - 1);

const activeSrc = computed(() => {
  const src = activeItem.value?.src || "";
  if (!src || retryCount.value === 0) return src;
  const sep = src.includes("?") ? "&" : "?";
  return `${src}${sep}retry=${retryCount.value}`;
});

const formattedTime = computed(() =>
  activeItem.value
    ? formatAbsolute(activeItem.value.createTime, { timeZone: props.timezone, seconds: true })
    : "",
);

function zoomIn() {
  zoom.value = Math.min(3, Number((zoom.value + 0.25).toFixed(2)));
}

function zoomOut() {
  zoom.value = Math.max(0.5, Number((zoom.value - 0.25).toFixed(2)));
}

function resetZoom() {
  zoom.value = 1;
}

function goPrev() {
  if (!hasPrev.value) return;
  const target = props.items[activeIndex.value - 1];
  if (target) emit("select", target.key);
}

function goNext() {
  if (!hasNext.value) return;
  const target = props.items[activeIndex.value + 1];
  if (target) emit("select", target.key);
}

function retryLoad() {
  loadState.value = "loading";
  retryCount.value += 1;
}

function trapFocus(event: KeyboardEvent) {
  const root = dialogRef.value;
  if (!root) return;
  const focusable = Array.from(
    root.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
    ),
  ).filter((el) => el.offsetParent !== null);
  if (!focusable.length) return;
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function onKeydown(event: KeyboardEvent) {
  if (!props.open) return;
  if (event.key === "Escape") {
    event.preventDefault();
    emit("close");
    return;
  }
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    goPrev();
    return;
  }
  if (event.key === "ArrowRight") {
    event.preventDefault();
    goNext();
    return;
  }
  if (event.key === "+" || event.key === "=") {
    event.preventDefault();
    zoomIn();
    return;
  }
  if (event.key === "-") {
    event.preventDefault();
    zoomOut();
    return;
  }
  if (event.key === "0") {
    event.preventDefault();
    resetZoom();
    return;
  }
  if (event.key === "Tab") {
    trapFocus(event);
  }
}

watch(
  () => activeItem.value?.key,
  () => {
    zoom.value = 1;
    loadState.value = "loading";
    retryCount.value = 0;
  },
);

watch(
  () => props.open,
  async (isOpen) => {
    if (isOpen) {
      previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      previousOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
      window.addEventListener("keydown", onKeydown);
      await nextTick();
      closeBtnRef.value?.focus();
    } else {
      window.removeEventListener("keydown", onKeydown);
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
      previousFocus = null;
    }
  },
  { immediate: true },
);

onUnmounted(() => {
  window.removeEventListener("keydown", onKeydown);
  if (props.open) {
    document.body.style.overflow = previousOverflow;
  }
});
</script>

<template>
  <Teleport to="body">
    <Transition name="m3-fade">
      <div
        v-if="open && activeItem"
        ref="dialogRef"
        class="fixed inset-0 z-[95] flex flex-col bg-[#0C110F]/[0.92] text-[#ECEFE9] backdrop-blur-md"
        role="dialog"
        aria-modal="true"
        aria-labelledby="wa-lightbox-title"
        aria-describedby="wa-lightbox-desc"
      >
        <!-- Top Floating M3 Toolbar -->
        <div
          class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-white/10 bg-black/40 px-4 py-3 sm:px-6"
        >
          <div class="min-w-0">
            <div class="flex flex-wrap items-center gap-2">
              <h2 id="wa-lightbox-title" class="truncate text-[14px] font-bold text-white">
                {{ activeItem.senderName }}
              </h2>
              <StatusPill
                :tone="activeItem.statusTone"
                :label="activeItem.statusLabel"
                size="xs"
              />
              <StatusPill
                v-if="activeItem.isNonOriginal"
                tone="info"
                label="非原图"
                size="xs"
              />
              <span
                v-if="items.length > 1"
                class="tabular shrink-0 rounded-full bg-white/15 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-white/90"
              >
                {{ activeIndex + 1 }} / {{ items.length }}
              </span>
            </div>
            <p id="wa-lightbox-desc" class="tabular mt-0.5 text-[11.5px] text-white/65">
              {{ formattedTime }}
            </p>
          </div>

          <!-- Expressive Pill Controls -->
          <div class="flex shrink-0 items-center gap-1.5">
            <div class="inline-flex items-center rounded-full bg-white/10 p-1">
              <button
                type="button"
                class="inline-flex h-8 w-8 items-center justify-center rounded-full text-white/85 transition-colors hover:bg-white/15 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-35"
                :disabled="zoom <= 0.5"
                aria-label="缩小"
                title="缩小 (-)"
                @click="zoomOut"
              >
                <ZoomOut class="h-4 w-4" />
              </button>
              <button
                type="button"
                class="tabular inline-flex h-8 min-w-[52px] items-center justify-center rounded-full px-2 font-mono text-[11.5px] font-semibold text-white transition-colors hover:bg-white/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                aria-label="重置缩放"
                title="重置缩放 (0)"
                @click="resetZoom"
              >
                {{ Math.round(zoom * 100) }}%
              </button>
              <button
                type="button"
                class="inline-flex h-8 w-8 items-center justify-center rounded-full text-white/85 transition-colors hover:bg-white/15 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-35"
                :disabled="zoom >= 3"
                aria-label="放大"
                title="放大 (+)"
                @click="zoomIn"
              >
                <ZoomIn class="h-4 w-4" />
              </button>
              <button
                v-if="zoom !== 1"
                type="button"
                class="inline-flex h-8 w-8 items-center justify-center rounded-full text-white/85 transition-colors hover:bg-white/15 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                aria-label="适应屏幕"
                title="适应屏幕 (0)"
                @click="resetZoom"
              >
                <RotateCcw class="h-3.5 w-3.5" />
              </button>
            </div>

            <a
              :href="activeItem.src"
              target="_blank"
              rel="noopener noreferrer"
              class="inline-flex h-9 w-9 items-center justify-center rounded-full bg-white/10 text-white/85 transition-colors hover:bg-white/20 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              :aria-label="activeItem.isThumbnailFallback ? '在新标签页打开缩略图' : '在新标签页打开原图'"
              :title="activeItem.isThumbnailFallback ? '在新标签页打开缩略图' : '在新标签页打开原图'"
            >
              <ExternalLink class="h-4 w-4" />
            </a>
            <a
              :href="activeItem.src"
              download
              class="inline-flex h-9 w-9 items-center justify-center rounded-full bg-white/10 text-white/85 transition-colors hover:bg-white/20 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              :aria-label="activeItem.isThumbnailFallback ? '下载缩略图' : '下载图片'"
              :title="activeItem.isThumbnailFallback ? '下载缩略图' : '下载图片'"
            >
              <Download class="h-4 w-4" />
            </a>

            <button
              ref="closeBtnRef"
              type="button"
              class="ml-1 inline-flex h-9 w-9 items-center justify-center rounded-full bg-white/20 text-white transition-all hover:bg-white/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary active:rounded-[12px]"
              aria-label="关闭预览"
              title="关闭 (Esc)"
              @click="emit('close')"
            >
              <X class="h-4 w-4" />
            </button>
          </div>
        </div>

        <!-- Thumbnail Fallback Notice -->
        <div
          v-if="activeItem.isThumbnailFallback"
          class="flex shrink-0 items-center justify-center gap-2 border-b border-warning/30 bg-warning/25 px-4 py-2 text-center text-[12px] font-medium text-amber-100"
        >
          <AlertTriangle class="h-4 w-4 shrink-0" />
          <span>
            当前展示的是缩略图（{{ activeItem.statusLabel }}）。{{ activeItem.recoveryHint }}
          </span>
        </div>

        <!-- Image Stage -->
        <div
          class="relative flex min-h-0 flex-1 items-center justify-center overflow-auto p-6"
          @click.self="emit('close')"
        >
          <!-- Previous Button -->
          <button
            v-if="items.length > 1"
            type="button"
            class="fixed left-3 top-1/2 z-10 inline-flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full bg-white/15 text-white backdrop-blur-md transition-all hover:bg-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary active:rounded-[14px] disabled:pointer-events-none disabled:opacity-25 sm:left-6"
            :disabled="!hasPrev"
            aria-label="上一张图片"
            title="上一张 (←)"
            @click.stop="goPrev"
          >
            <ChevronLeft class="h-5 w-5" />
          </button>

          <!-- Next Button -->
          <button
            v-if="items.length > 1"
            type="button"
            class="fixed right-3 top-1/2 z-10 inline-flex h-11 w-11 -translate-y-1/2 items-center justify-center rounded-full bg-white/15 text-white backdrop-blur-md transition-all hover:bg-white/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary active:rounded-[14px] disabled:pointer-events-none disabled:opacity-25 sm:right-6"
            :disabled="!hasNext"
            aria-label="下一张图片"
            title="下一张 (→)"
            @click.stop="goNext"
          >
            <ChevronRight class="h-5 w-5" />
          </button>

          <!-- Loading Spinner -->
          <div
            v-if="loadState === 'loading'"
            class="pointer-events-none absolute inset-0 flex items-center justify-center"
            aria-live="polite"
          >
            <span class="h-7 w-7 animate-spin rounded-full border-2 border-white/25 border-t-white" />
          </div>

          <!-- Error Fallback -->
          <div
            v-if="loadState === 'error'"
            class="flex max-w-sm flex-col items-center gap-3 rounded-[24px] bg-white/10 p-7 text-center backdrop-blur-md"
          >
            <div class="flex h-12 w-12 items-center justify-center rounded-[16px] bg-error-container text-on-error-container">
              <ImageOff class="h-6 w-6" />
            </div>
            <div class="text-[15px] font-semibold text-white">图片加载失败</div>
            <p class="text-[12.5px] leading-relaxed text-white/75">
              无法读取该归档图片，请确认登录会话有效或稍后重试。
            </p>
            <button
              type="button"
              class="mt-1 inline-flex items-center gap-1.5 rounded-full bg-white/20 px-4 py-2 text-[12.5px] font-semibold text-white transition-colors hover:bg-white/30"
              @click="retryLoad"
            >
              <RefreshCw class="h-3.5 w-3.5" />
              重试加载
            </button>
          </div>

          <img
            v-else
            :key="`${activeItem.key}:${retryCount}`"
            :src="activeSrc"
            :alt="`${activeItem.senderName} 发送的图片`"
            class="max-h-full max-w-full rounded-[14px] object-contain shadow-m3-4 transition-transform duration-150"
            :class="loadState === 'loaded' ? 'opacity-100' : 'opacity-0'"
            :style="
              zoom !== 1 ? { transform: `scale(${zoom})`, transformOrigin: 'center center' } : undefined
            "
            @load="loadState = 'loaded'"
            @error="loadState = 'error'"
            @dblclick="zoom === 1 ? (zoom = 2) : resetZoom()"
          />
        </div>

        <!-- Bottom Metadata Strip -->
        <div
          class="flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-white/10 bg-black/40 px-4 py-2.5 text-[11.5px] text-white/70 sm:px-6"
        >
          <div class="flex flex-wrap items-center gap-x-3.5 gap-y-1 font-mono">
            <span>消息 #{{ activeItem.messageId }}</span>
            <span v-if="activeItem.width && activeItem.height" class="tabular">
              {{ activeItem.width }} × {{ activeItem.height }}
            </span>
            <span v-if="activeItem.sizeBytes" class="tabular">
              {{ formatByteSize(activeItem.sizeBytes) }}
            </span>
            <span v-if="activeItem.mimeType">{{ activeItem.mimeType }}</span>
          </div>
          <div class="hidden text-white/55 sm:block">
            ← / → 切换 · +/- 缩放 · 双击放大 · Esc 关闭
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>
