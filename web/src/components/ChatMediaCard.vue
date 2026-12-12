<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import {
  AlertTriangle,
  CloudOff,
  FileQuestion,
  HardDrive,
  Image as ImageIcon,
  ImageOff,
  KeyRound,
  Maximize2,
  RefreshCw,
  Wrench,
} from "lucide-vue-next";
import StatusPill from "./ui/StatusPill.vue";
import type { AccountSourceType } from "../types";
import {
  computeMediaFrameSize,
  formatByteSize,
  type MediaStatusIconKey,
  type ResolvedImageMedia,
} from "../media";

const props = withDefaults(
  defineProps<{
    items: ResolvedImageMedia[];
    legacyImage?: boolean;
    senderName: string;
    isSelf: boolean;
    caption?: string;
    sourceType?: AccountSourceType;
  }>(),
  {
    legacyImage: false,
    caption: "",
    sourceType: "wechat",
  },
);

const emit = defineEmits<{
  openPreview: [mediaKey: string];
}>();

const loadState = reactive<Record<string, "loading" | "loaded" | "error">>({});
const retryNonce = reactive<Record<string, number>>({});

watch(
  () => new Map(props.items.map((item) => [item.key, item.displayUrl])),
  (sources, previous) => {
    for (const [key, url] of previous) {
      if (sources.get(key) !== url || !sources.has(key)) {
        delete loadState[key];
        delete retryNonce[key];
      }
    }
  },
);

const showCaption = computed(() => {
  const text = props.caption.trim();
  if (!text) return false;
  return text !== "图片消息" && text !== "[图片]";
});

function imageSrc(item: ResolvedImageMedia): string {
  const base = item.displayUrl || "";
  const attempt = retryNonce[item.key] || 0;
  if (!base || attempt === 0) return base;
  const sep = base.includes("?") ? "&" : "?";
  return `${base}${sep}retry=${attempt}`;
}

function onLoad(key: string) {
  loadState[key] = "loaded";
}

function onError(key: string) {
  loadState[key] = "error";
}

function retryLoad(key: string) {
  loadState[key] = "loading";
  retryNonce[key] = (retryNonce[key] || 0) + 1;
}

function frameSize(item: ResolvedImageMedia) {
  return computeMediaFrameSize(item.width, item.height, 260, 260);
}

function frameStyle(item: ResolvedImageMedia) {
  const size = frameSize(item);
  return {
    width: `${size.width}px`,
    height: `${size.height}px`,
  };
}

function showPreviewLabel(item: ResolvedImageMedia): boolean {
  if (!item.isThumbnailFallback) return true;
  return frameSize(item).width >= 184;
}

function fallbackBadgeClass(tone: string) {
  if (tone === "danger") {
    return "bg-error-container/95 text-on-error-container ring-error/25";
  }
  if (tone === "warning") {
    return "bg-warning-container/95 text-on-warning-container ring-warning/25";
  }
  if (tone === "info") {
    return "bg-info-container/95 text-on-info-container ring-info/25";
  }
  if (tone === "success") {
    return "bg-success-container/95 text-on-success-container ring-success/25";
  }
  return "bg-surface-high/95 text-on-surface ring-outline-variant/65";
}

function statusIcon(icon: MediaStatusIconKey) {
  if (icon === "cloud-off") return CloudOff;
  if (icon === "key") return KeyRound;
  if (icon === "wrench") return Wrench;
  if (icon === "scale") return HardDrive;
  if (icon === "error") return AlertTriangle;
  if (icon === "unsupported") return FileQuestion;
  return ImageIcon;
}

function toneBoxClass(tone: string) {
  if (tone === "danger") return "bg-error-container/55 text-on-error-container";
  if (tone === "warning") return "bg-warning-container/60 text-on-warning-container";
  if (tone === "info") return "bg-info-container/60 text-on-info-container";
  if (tone === "success") return "bg-success-container/55 text-on-success-container";
  return "bg-surface-container text-on-surface";
}

function toneIconClass(tone: string) {
  if (tone === "danger") return "bg-error text-on-error";
  if (tone === "warning") return "bg-warning text-on-warning";
  if (tone === "info") return "bg-info text-on-info";
  if (tone === "success") return "bg-success text-on-success";
  return "bg-surface-lowest text-on-surface-variant";
}
</script>

<template>
  <div class="space-y-2">
    <!-- Media items returned by backend -->
    <template v-if="items.length">
      <div v-for="item in items" :key="item.key" class="max-w-full">
        <!-- Viewable Image or Thumbnail Fallback -->
        <div
          v-if="item.displayUrl"
          class="m3-media-card overflow-hidden rounded-[16px] border border-outline-variant/60 bg-surface-lowest shadow-m3-1"
          :class="item.isThumbnailFallback ? 'max-w-[280px]' : 'inline-block max-w-full'"
        >
          <!-- Network / Decode Error Fallback -->
          <div
            v-if="loadState[item.key] === 'error'"
            class="flex flex-col items-center justify-center gap-2 bg-surface-container p-4 text-center"
            :style="frameStyle(item)"
          >
            <div class="flex h-10 w-10 items-center justify-center rounded-[14px] bg-error-container text-on-error-container">
              <ImageOff class="h-5 w-5" />
            </div>
            <div class="text-[12.5px] font-semibold text-on-surface">图片加载失败</div>
            <p class="text-[11px] leading-snug text-on-surface-variant">
              网络异常、文件暂不可读或会话已过期
            </p>
            <button
              type="button"
              class="md-btn-tonal md-btn-sm mt-0.5"
              @click="retryLoad(item.key)"
            >
              <RefreshCw class="h-3.5 w-3.5" />
              重试加载
            </button>
          </div>

          <button
            v-else
            type="button"
            class="m3-media-trigger relative block max-w-full cursor-pointer overflow-hidden bg-surface-container text-left outline-none"
            :style="frameStyle(item)"
            :aria-label="`预览图片：${senderName}，${item.isNonOriginal ? '非原图，' : ''}${item.info.label}`"
            @click="emit('openPreview', item.key)"
          >
            <div
              v-if="loadState[item.key] !== 'loaded'"
              class="absolute inset-0 animate-pulse bg-surface-high motion-reduce:animate-none"
              aria-hidden="true"
            />
            <img
              :src="imageSrc(item)"
              :alt="`${senderName} 发送的图片（${item.info.label}）`"
              loading="lazy"
              decoding="async"
              class="m3-media-img block h-full w-full object-cover"
              :class="loadState[item.key] === 'loaded' ? 'opacity-100' : 'opacity-0'"
              @load="onLoad(item.key)"
              @error="onError(item.key)"
            />

            <!-- M3 Tonal State Layer -->
            <span
              class="m3-media-state-layer pointer-events-none absolute inset-0"
              aria-hidden="true"
            />

            <!-- M3 Inset Interactive Outline & Dual-Ring Keyboard Focus Indicator -->
            <span
              class="m3-media-outline pointer-events-none absolute inset-0"
              :class="item.isThumbnailFallback ? 'rounded-t-[15px]' : 'rounded-[15px]'"
              aria-hidden="true"
            />

            <!-- M3 Tonal Preview Entry Pill (Primary Container Role) -->
            <span
              class="m3-media-reveal m3-media-preview-chip pointer-events-none absolute right-2 top-2 inline-flex h-7 items-center justify-center rounded-full bg-primary-container text-on-primary-container shadow-m3-2 ring-1 ring-primary/25"
              :class="showPreviewLabel(item) ? 'gap-1 px-2.5 text-[11px] font-semibold leading-none' : 'w-7'"
              aria-hidden="true"
            >
              <Maximize2 class="h-3.5 w-3.5 shrink-0" />
              <span v-if="showPreviewLabel(item)">预览</span>
            </span>

            <!-- Non-Original Corner Badge (M3 Informational Container Role) -->
            <span
              v-if="item.isNonOriginal && !item.isThumbnailFallback"
              class="pointer-events-none absolute left-2 top-2 rounded-full bg-info-container/95 px-2.5 py-0.5 text-[10.5px] font-semibold leading-snug text-on-info-container shadow-m3-1 ring-1 ring-info/25"
              aria-hidden="true"
            >
              非原图
            </span>

            <!-- Thumbnail Fallback Corner Badge (M3 Semantic Container Role) -->
            <span
              v-if="item.isThumbnailFallback"
              class="pointer-events-none absolute left-2 top-2 rounded-full px-2.5 py-0.5 text-[10.5px] font-semibold leading-snug shadow-m3-1 ring-1"
              :class="fallbackBadgeClass(item.info.tone)"
              aria-hidden="true"
            >
              {{ item.info.shortLabel }}
            </span>

            <!-- Resolution & Size Pill on Hover / Focus (M3 Inverse Surface Role) -->
            <span
              v-else-if="item.sizeBytes || (item.width && item.height)"
              class="m3-media-reveal m3-media-meta-chip tabular pointer-events-none absolute bottom-2 right-2 rounded-full bg-inverse-surface/95 px-2.5 py-0.5 font-mono text-[10.5px] font-medium leading-snug text-inverse-on-surface shadow-m3-1 ring-1 ring-inverse-on-surface/15"
              aria-hidden="true"
            >
              <template v-if="item.width && item.height">{{ item.width }}×{{ item.height }}</template>
              <template v-if="item.width && item.height && item.sizeBytes"> · </template>
              <template v-if="item.sizeBytes">{{ formatByteSize(item.sizeBytes) }}</template>
            </span>
          </button>

          <!-- Thumbnail Fallback Info Footer -->
          <div
            v-if="item.isThumbnailFallback"
            class="space-y-1.5 border-t border-outline-variant/50 bg-surface-lowest px-3 py-2.5 text-left"
          >
            <div class="flex flex-wrap items-center justify-between gap-1.5">
              <StatusPill :tone="item.info.tone" :label="item.info.label" size="xs" />
              <span v-if="item.sizeBytes" class="tabular font-mono text-[10.5px] text-on-surface-variant">
                {{ formatByteSize(item.sizeBytes) }}
              </span>
            </div>
            <p v-if="item.recoveryHint" class="text-[11.5px] leading-snug text-on-surface-variant">
              {{ item.recoveryHint }}
            </p>
            <p
              v-if="item.errorSummary && item.errorSummary !== item.recoveryHint"
              class="text-[11px] leading-snug text-on-surface-variant/80"
            >
              {{ item.errorSummary }}
            </p>
          </div>
        </div>

        <!-- Non-viewable Media Diagnostic Card -->
        <div
          v-else
          class="w-[264px] max-w-full rounded-[16px] p-3.5 text-left"
          :class="toneBoxClass(item.info.tone)"
          role="status"
        >
          <div class="flex items-start gap-3">
            <div
              class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px]"
              :class="toneIconClass(item.info.tone)"
            >
              <component :is="statusIcon(item.info.icon)" class="h-4 w-4" />
            </div>
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="text-[12.5px] font-bold">{{ item.info.label }}</span>
              </div>
              <p v-if="item.recoveryHint" class="text-[11.5px] leading-relaxed opacity-90">
                {{ item.recoveryHint }}
              </p>
              <p
                v-if="item.errorSummary && item.errorSummary !== item.recoveryHint"
                class="text-[11px] leading-snug opacity-75"
              >
                诊断：{{ item.errorSummary }}
              </p>
              <div
                v-if="item.sizeBytes || item.mimeType"
                class="flex flex-wrap items-center gap-2 pt-0.5 font-mono text-[10.5px] opacity-75"
              >
                <span v-if="item.sizeBytes" class="tabular">{{ formatByteSize(item.sizeBytes) }}</span>
                <span v-if="item.mimeType">{{ item.mimeType }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </template>

    <!-- Legacy Image Message Without Media Records -->
    <div
      v-else-if="legacyImage"
      class="w-[256px] max-w-full rounded-[16px] bg-surface-container p-3.5 text-left text-on-surface"
    >
      <div class="flex items-start gap-3">
        <div
          class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px] bg-surface-lowest text-on-surface-variant"
        >
          <ImageIcon class="h-4 w-4" />
        </div>
        <div class="min-w-0 flex-1 space-y-1">
          <div class="text-[12.5px] font-bold text-on-surface">历史图片未归档</div>
          <p class="text-[11.5px] leading-relaxed text-on-surface-variant">
            {{ sourceType === "mobile_office"
              ? "可在上方工具栏启动「图片回填」，尝试补齐该消息的原图。"
              : "该消息暂无图片媒体记录，可在上方工具栏启动「图片回填」尝试从本机补齐。" }}
          </p>
        </div>
      </div>
    </div>

    <!-- Optional Extra Caption -->
    <div
      v-if="showCaption"
      class="min-w-0 whitespace-pre-wrap break-words px-1 text-[12.5px] leading-relaxed [overflow-wrap:anywhere]"
      :class="isSelf ? 'text-on-primary-container' : 'text-on-surface-variant'"
    >
      {{ caption }}
    </div>
  </div>
</template>

<style scoped>
.m3-media-card {
  transition:
    border-color 180ms var(--md-motion-effects),
    box-shadow 180ms var(--md-motion-effects);
}

.m3-media-img {
  transition: opacity 200ms var(--md-motion-effects);
}

.m3-media-state-layer {
  background-color: rgb(var(--md-primary) / 0);
  transition: background-color 180ms var(--md-motion-effects);
}

.m3-media-outline {
  box-shadow: inset 0 0 0 0 transparent;
  transition: box-shadow 180ms var(--md-motion-effects);
}

.m3-media-reveal {
  opacity: 0;
  transform: translateY(3px) scale(0.96);
  transition:
    opacity 180ms var(--md-motion-effects),
    transform 200ms var(--md-motion-standard);
}

@media (hover: hover) and (pointer: fine) {
  .m3-media-card:has(.m3-media-trigger:hover) {
    border-color: rgb(var(--md-primary) / 0.52);
    box-shadow:
      0 1px 2px 0 rgb(var(--md-shadow) / 0.16),
      0 2px 6px 2px rgb(var(--md-shadow) / 0.1);
  }

  .m3-media-trigger:hover .m3-media-state-layer {
    background-color: rgb(var(--md-primary) / 0.1);
  }

  .m3-media-trigger:hover .m3-media-outline {
    box-shadow: inset 0 0 0 1.5px rgb(var(--md-primary) / 0.34);
  }

  .m3-media-trigger:hover .m3-media-reveal {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

.m3-media-card:has(.m3-media-trigger:focus-visible) {
  border-color: rgb(var(--md-primary));
  box-shadow:
    0 1px 2px 0 rgb(var(--md-shadow) / 0.16),
    0 2px 6px 2px rgb(var(--md-shadow) / 0.1);
}

.m3-media-trigger:focus-visible .m3-media-state-layer {
  background-color: rgb(var(--md-primary) / 0.14);
}

.m3-media-trigger:focus-visible .m3-media-outline {
  box-shadow:
    inset 0 0 0 2px rgb(var(--md-primary)),
    inset 0 0 0 4px rgb(var(--md-surface-container-lowest));
}

.m3-media-trigger:focus-visible .m3-media-reveal {
  opacity: 1;
  transform: translateY(0) scale(1);
}

.m3-media-trigger:active .m3-media-state-layer {
  background-color: rgb(var(--md-primary) / 0.18);
}

@media (prefers-reduced-motion: reduce) {
  .m3-media-card,
  .m3-media-img,
  .m3-media-state-layer,
  .m3-media-outline,
  .m3-media-reveal {
    transition: none !important;
  }

  .m3-media-reveal {
    transform: none !important;
  }
}
</style>
