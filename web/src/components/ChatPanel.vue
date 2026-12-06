<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { ArrowDown, Loader2 } from "lucide-vue-next";
import { api, formatTime } from "../api";
import type { Conversation, Message } from "../types";

const props = defineProps<{ channelId: number; conversation: Conversation | null }>();
const messages = ref<Message[]>([]);
const loading = ref(false);
const loadingMore = ref(false);
const error = ref("");
const hasMore = ref(false);
const nextBeforeId = ref<number | null>(null);
const nextBeforeTime = ref<string | null>(null);
const scroller = ref<HTMLElement | null>(null);
let loadToken = 0;

const grouped = computed(() => {
  const groups: Array<{ date: string; items: Message[] }> = [];
  for (const message of messages.value) {
    const date = new Date(message.create_time).toLocaleDateString("zh-CN", { year: "numeric", month: "long", day: "numeric", weekday: "long" });
    const last = groups[groups.length - 1];
    if (last && last.date === date) last.items.push(message);
    else groups.push({ date, items: [message] });
  }
  return groups;
});

function isSystem(message: Message) {
  return message.msg_type === "系统" || message.content_text.startsWith("[撤回]") || message.content_text.startsWith("[系统]");
}

function timeOf(message: Message) {
  return new Date(message.create_time).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
}

async function load() {
  const token = ++loadToken;
  messages.value = [];
  hasMore.value = false;
  nextBeforeId.value = null;
  nextBeforeTime.value = null;
  if (!props.conversation) return;
  loading.value = true;
  error.value = "";
  try {
    const data = await api<{ messages: Message[]; has_more: boolean; next_before_id: number | null; next_before_time: string | null }>(
      `/channels/${props.channelId}/messages?conversation_id=${props.conversation.id}&limit=50`
    );
    if (token !== loadToken) return;
    messages.value = data.messages;
    hasMore.value = data.has_more;
    nextBeforeId.value = data.next_before_id;
    nextBeforeTime.value = data.next_before_time;
    loading.value = false;
    await nextTick();
    scroller.value?.scrollTo({ top: scroller.value.scrollHeight });
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
}

async function loadOlder() {
  if (!props.conversation || !nextBeforeId.value || loadingMore.value) return;
  const token = loadToken;
  const conversationId = props.conversation.id;
  loadingMore.value = true;
  const oldHeight = scroller.value?.scrollHeight || 0;
  try {
    const params = new URLSearchParams({
      conversation_id: String(props.conversation.id),
      limit: "50",
      before_id: String(nextBeforeId.value),
    });
    if (nextBeforeTime.value) params.set("before_time", nextBeforeTime.value);
    const data = await api<{ messages: Message[]; has_more: boolean; next_before_id: number | null; next_before_time: string | null }>(
      `/channels/${props.channelId}/messages?${params}`
    );
    if (token !== loadToken || props.conversation?.id !== conversationId) return;
    messages.value = [...data.messages, ...messages.value];
    hasMore.value = data.has_more;
    nextBeforeId.value = data.next_before_id;
    nextBeforeTime.value = data.next_before_time;
    await nextTick();
    if (scroller.value) scroller.value.scrollTop = scroller.value.scrollHeight - oldHeight;
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loadingMore.value = false;
  }
}

watch(() => [props.channelId, props.conversation?.id], load, { immediate: true });
</script>

<template>
  <div class="flex h-[calc(100vh-13rem)] min-h-[420px] flex-col overflow-hidden rounded-2xl border border-base-300 bg-base-100">
    <div class="flex items-center justify-between border-b border-base-300 px-4 py-3">
      <div class="min-w-0">
        <div class="truncate text-sm font-semibold">{{ conversation?.display_name || "选择一个会话" }}</div>
        <div class="truncate text-[11px] text-base-content/40">{{ conversation?.username }}</div>
      </div>
      <button v-if="hasMore" class="btn btn-ghost btn-xs" :disabled="loadingMore" @click="loadOlder">
        <Loader2 v-if="loadingMore" class="h-3.5 w-3.5 animate-spin" /><ArrowDown v-else class="h-3.5 w-3.5" />更早
      </button>
    </div>

    <div ref="scroller" class="chat-wall flex-1 overflow-y-auto px-4 py-4 scroll-thin">
      <div v-if="loading" class="flex h-full items-center justify-center"><span class="loading loading-spinner text-primary" /></div>
      <div v-else-if="error" class="py-10 text-center text-sm text-error">{{ error }}</div>
      <div v-else-if="!conversation" class="flex h-full items-center justify-center text-sm text-base-content/45">从左侧选择一个会话</div>
      <div v-else-if="!messages.length" class="flex h-full items-center justify-center text-sm text-base-content/45">这个会话还没有归档消息</div>
      <template v-else>
        <div v-for="group in grouped" :key="group.date">
          <div class="my-5 flex items-center gap-3 text-[11px] text-base-content/35">
            <div class="h-px flex-1 bg-base-300" />
            {{ group.date }}
            <div class="h-px flex-1 bg-base-300" />
          </div>
          <div v-for="message in group.items" :key="message.id" class="mb-4 flex gap-2.5" :class="isSystem(message) ? 'justify-center' : message.is_self ? 'flex-row-reverse' : ''">
            <div v-if="!isSystem(message)" class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[11px] font-semibold" :class="message.is_self ? 'bg-primary/15 text-primary' : 'bg-base-300 text-base-content/60'">
              {{ (message.sender_display_name || "?").slice(0, 1) }}
            </div>
            <div class="max-w-[78%]">
              <div v-if="!isSystem(message)" class="mb-1 flex items-center gap-2 text-[11px] text-base-content/40" :class="message.is_self ? 'justify-end' : ''">
                <span>{{ message.sender_display_name || message.sender_username }}</span>
                <span>{{ timeOf(message) }}</span>
              </div>
              <div v-if="isSystem(message)" class="rounded-full bg-base-200 px-3 py-1 text-center text-[11px] text-base-content/45">{{ message.content_text }}</div>
              <div v-else class="whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2.5 text-sm shadow-sm" :class="message.is_self ? 'rounded-tr-md bg-primary text-primary-content' : 'rounded-tl-md bg-base-100 text-base-content'">
                {{ message.content_text }}
              </div>
            </div>
          </div>
        </div>
      </template>
    </div>
  </div>
</template>
