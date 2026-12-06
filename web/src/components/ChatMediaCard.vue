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
  }>(),
  {
    legacyImage: false,
    caption: "",
  },
);

const emit = defineEmits<{
  openPreview: [mediaKey: string];
}>();

const loadState = reactive<Record<string, "loading" | "loaded" | "error">>({});
const retryNonce = reactive<Record<string, number>>({});

watch(
  () => props.items.map((item) => `${item.key}:${item.displayUrl || ""}`).join("|"),
  () => {
    for (const key of Object.keys(loadState)) {
      if (!props.items.some((item) => item.key === key)) {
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

function frameStyle(item: ResolvedImageMedia) {
  const size = computeMediaFrameSize(item.width, item.height, 260, 260);
  return {
    width: `${size.width}px`,
    height: `${size.height}px`,
  };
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
  if (tone === "danger") return "border-danger/25 bg-danger/5";
  if (tone === "warning") return "border-warn/25 bg-warn/5";
  if (tone === "info") return "border-info/25 bg-info/5";
  if (tone === "success") return "border-ok/25 bg-ok/5";
  return "border-line bg-subtle/60";
}

function toneIconClass(tone: string) {
  if (tone === "danger") return "border-danger/25 bg-danger/10 text-danger";
  if (tone === "warning") return "border-warn/25 bg-warn/10 text-warn";
  if (tone === "info") return "border-info/25 bg-info/10 text-info";
  if (tone === "success") return "border-ok/25 bg-ok/10 text-ok";
  return "border-line bg-surface text-ink-2";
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
          class="overflow-hidden rounded-xl border border-line bg-surface shadow-hairline"
          :class="item.isThumbnailFallback ? 'max-w-[280px]' : 'inline-block max-w-full'"
        >
          <div
            v-if="loadState[item.key] === 'error'"
            class="flex flex-col items-center justify-center gap-2 bg-subtle/70 p-4 text-center"
            :style="frameStyle(item)"
          >
            <ImageOff class="h-5 w-5 text-danger" />
            <div class="text-xs font-medium text-ink">图片加载失败</div>
            <p class="text-[11px] leading-snug text-ink-3">
              网络异常、文件暂不可读或登录状态已过期
            </p>
            <button
              type="button"
              class="wa-btn px-2.5 py-1 text-[11px]"
              @click="retryLoad(item.key)"
            >
              <RefreshCw class="h-3 w-3" />
              重试加载
            </button>
          </div>

          <button
            v-else
            type="button"
            class="group/img relative block max-w-full overflow-hidden bg-subtle/60 text-left focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
            :style="frameStyle(item)"
            :aria-label="`预览图片：${senderName}，${item.info.label}`"
            @click="emit('openPreview', item.key)"
          >
            <div
              v-if="loadState[item.key] !== 'loaded'"
              class="absolute inset-0 animate-pulse bg-subtle"
              aria-hidden="true"
            />
            <img
              :src="imageSrc(item)"
              :alt="`${senderName} 发送的图片（${item.info.label}）`"
              loading="lazy"
              decoding="async"
              class="h-full w-full object-cover transition-transform duration-200 group-hover/img:scale-[1.02]"
              :class="loadState[item.key] === 'loaded' ? 'opacity-100' : 'opacity-0'"
              @load="onLoad(item.key)"
              @error="onError(item.key)"
            />

            <!-- Subtle Expand Affordance -->
            <span
              class="pointer-events-none absolute right-2 top-2 inline-flex h-6 w-6 items-center justify-center rounded-lg bg-black/55 text-white opacity-0 backdrop-blur-sm transition-opacity group-hover/img:opacity-100 group-focus-visible/img:opacity-100"
              aria-hidden="true"
            >
              <Maximize2 class="h-3.5 w-3.5" />
            </span>

            <!-- Compact Status Corner Badge when Thumbnail Fallback -->
            <span
              v-if="item.isThumbnailFallback"
              class="pointer-events-none absolute left-2 top-2 rounded-full bg-black/65 px-2 py-0.5 text-[10px] font-medium text-white backdrop-blur-sm"
            >
              {{ item.info.shortLabel }}
            </span>

            <!-- Size/Resolution Pill on Hover for Full Images -->
            <span
              v-else-if="item.sizeBytes || (item.width && item.height)"
              class="pointer-events-none absolute bottom-1.5 right-1.5 rounded-md bg-black/55 px-1.5 py-0.5 font-mono text-[10px] text-white/95 opacity-0 backdrop-blur-sm transition-opacity group-hover/img:opacity-100"
            >
              <template v-if="item.width && item.height">{{ item.width }}×{{ item.height }}</template>
              <template v-if="item.width && item.height && item.sizeBytes"> · </template>
              <template v-if="item.sizeBytes">{{ formatByteSize(item.sizeBytes) }}</template>
            </span>
          </button>

          <!-- Thumbnail Fallback Info Footer -->
          <div
            v-if="item.isThumbnailFallback"
            class="space-y-1 border-t border-line bg-surface px-2.5 py-2 text-left"
          >
            <div class="flex flex-wrap items-center justify-between gap-1.5">
              <StatusPill :tone="item.info.tone" :label="item.info.label" size="xs" />
              <span v-if="item.sizeBytes" class="tabular font-mono text-[10px] text-ink-3">
                {{ formatByteSize(item.sizeBytes) }}
              </span>
            </div>
            <p v-if="item.recoveryHint" class="text-[11px] leading-snug text-ink-2">
              {{ item.recoveryHint }}
            </p>
            <p
              v-if="item.errorSummary && item.errorSummary !== item.recoveryHint"
              class="text-[10.5px] leading-snug text-ink-3"
            >
              {{ item.errorSummary }}
            </p>
          </div>
        </div>

        <!-- Non-viewable Media State Card -->
        <div
          v-else
          class="w-[260px] max-w-full rounded-xl border p-3 text-left"
          :class="toneBoxClass(item.info.tone)"
          role="status"
        >
          <div class="flex items-start gap-2.5">
            <div
              class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border"
              :class="toneIconClass(item.info.tone)"
            >
              <component :is="statusIcon(item.info.icon)" class="h-4 w-4" />
            </div>
            <div class="min-w-0 flex-1 space-y-1">
              <div class="flex flex-wrap items-center gap-1.5">
                <span class="text-xs font-semibold text-ink">{{ item.info.label }}</span>
                <StatusPill :tone="item.info.tone" :label="item.info.shortLabel" :dot="false" size="xs" />
              </div>
              <p v-if="item.recoveryHint" class="text-[11px] leading-relaxed text-ink-2">
                {{ item.recoveryHint }}
              </p>
              <p
                v-if="item.errorSummary && item.errorSummary !== item.recoveryHint"
                class="text-[10.5px] leading-snug text-ink-3"
              >
                诊断：{{ item.errorSummary }}
              </p>
              <div
                v-if="item.sizeBytes || item.mimeType"
                class="flex flex-wrap items-center gap-2 pt-0.5 font-mono text-[10px] text-ink-3"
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
      class="w-[248px] max-w-full rounded-xl border border-line bg-subtle/60 p-3 text-left"
    >
      <div class="flex items-start gap-2.5">
        <div
          class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-ink-2"
        >
          <ImageIcon class="h-4 w-4" />
        </div>
        <div class="min-w-0 flex-1 space-y-1">
          <div class="flex items-center gap-1.5">
            <span class="text-xs font-semibold text-ink">历史图片未归档</span>
          </div>
          <p class="text-[11px] leading-relaxed text-ink-2">
            该消息暂无图片媒体记录，可在通道详情启动「历史图片回填」尝试从本机补齐。
          </p>
        </div>
      </div>
    </div>

    <!-- Optional Extra Caption -->
    <div
      v-if="showCaption"
      class="whitespace-pre-wrap break-words text-xs leading-relaxed"
      :class="isSelf ? 'text-bubble-out-ink/90' : 'text-ink-2'"
    >
      {{ caption }}
    </div>
  </div>
</template>
