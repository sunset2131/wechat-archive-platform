<script setup lang="ts">
import { computed } from "vue";
import {
  Contact,
  FileQuestion,
  FileText,
  Film,
  Image as ImageIcon,
  Link2,
  MapPin,
  Mic,
  Quote,
  Smile,
} from "lucide-vue-next";
import type { ClassifiedMessage, MessageVisualKind } from "../chat";
import { isMobileOfficeSource } from "../source";
import type { AccountSourceType } from "../types";

const props = withDefaults(
  defineProps<{
    classified: ClassifiedMessage;
    isSelf: boolean;
    sourceType?: AccountSourceType;
  }>(),
  {
    sourceType: "wechat",
  },
);

function kindIcon(kind: MessageVisualKind) {
  if (kind === "image") return ImageIcon;
  if (kind === "voice") return Mic;
  if (kind === "video") return Film;
  if (kind === "file") return FileText;
  if (kind === "link") return Link2;
  if (kind === "quote") return Quote;
  if (kind === "sticker") return Smile;
  if (kind === "contact") return Contact;
  if (kind === "location") return MapPin;
  if (kind === "unknown") return FileQuestion;
  return null;
}

const isMobileOffice = computed(() => isMobileOfficeSource(props.sourceType));
const tagClass = computed(() => {
  if (isMobileOffice.value) return "bg-surface-container text-on-surface-variant";
  return props.isSelf
    ? "bg-on-primary-container/10 text-on-primary-container"
    : "bg-surface-container text-on-surface-variant";
});
</script>

<template>
  <div
    class="min-w-0 max-w-full"
    :data-message-source="isMobileOffice ? 'mobile_office' : 'wechat'"
  >
    <div
      v-if="classified.tag"
      class="mb-1.5 inline-flex max-w-full items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-semibold"
      :class="tagClass"
      :data-testid="isMobileOffice ? 'mobile-office-message-placeholder' : undefined"
      :aria-label="
        isMobileOffice
          ? `移动办公消息类型：${classified.tag}，仅显示占位，附件不可查看`
          : undefined
      "
    >
      <component :is="kindIcon(classified.kind)" v-if="kindIcon(classified.kind)" class="h-3 w-3 shrink-0" />
      <span class="truncate">{{ classified.tag }}</span>
      <span v-if="isMobileOffice" class="shrink-0 font-normal opacity-75">· 占位</span>
    </div>

    <div class="min-w-0 whitespace-pre-wrap break-words [overflow-wrap:anywhere]">
      {{ classified.body }}
    </div>

    <div
      v-if="classified.quote && !isMobileOffice"
      class="mt-1.5 min-w-0 rounded-[12px] border-l-2 px-2.5 py-1.5 text-[12.5px] leading-[1.5]"
      :class="
        isSelf
          ? 'border-on-primary-container/35 bg-on-primary-container/10 text-on-primary-container'
          : 'border-outline-variant bg-surface-container text-on-surface-variant'
      "
    >
      <div
        v-if="classified.quote.displayName"
        class="mb-0.5 truncate text-[11px] font-semibold opacity-80"
      >
        {{ classified.quote.displayName }}
      </div>
      <div
        class="min-w-0 whitespace-pre-wrap break-words [overflow-wrap:anywhere]"
        :class="classified.quote.isPlaceholder ? 'italic opacity-75' : ''"
      >
        {{ classified.quote.preview }}
      </div>
    </div>
  </div>
</template>
