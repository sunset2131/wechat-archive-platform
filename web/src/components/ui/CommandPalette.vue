<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  ArrowRight,
  LayoutDashboard,
  ListChecks,
  Moon,
  Play,
  Plus,
  Radio,
  Search,
  Settings,
  Sun,
} from "lucide-vue-next";
import { api } from "../../api";
import { useUi } from "../../stores/ui";
import { useWorkspace } from "../../stores/workspace";

interface PaletteItem {
  id: string;
  group: string;
  label: string;
  hint?: string;
  keywords: string;
  icon: typeof Search;
  run: () => unknown | Promise<unknown>;
}

const router = useRouter();
const ui = useUi();
const workspace = useWorkspace();

const query = ref("");
const activeIndex = ref(0);
const inputRef = ref<HTMLInputElement | null>(null);

const items = computed<PaletteItem[]>(() => {
  const list: PaletteItem[] = [
    {
      id: "nav-dashboard",
      group: "页面导航",
      label: "前往总览",
      hint: "/dashboard",
      keywords: "dashboard overview 总览 首页 统计",
      icon: LayoutDashboard,
      run: () => router.push("/dashboard"),
    },
    {
      id: "nav-channels",
      group: "页面导航",
      label: "前往通道目录",
      hint: "/channels",
      keywords: "channels 通道 列表 白名单",
      icon: Radio,
      run: () => router.push("/channels"),
    },
    {
      id: "nav-runs",
      group: "页面导航",
      label: "前往运行监控",
      hint: "/runs",
      keywords: "runs logs 运行 记录 日志 监控",
      icon: ListChecks,
      run: () => router.push("/runs"),
    },
    {
      id: "nav-settings",
      group: "页面导航",
      label: "前往系统设置",
      hint: "/settings",
      keywords: "settings smtp token 设置 邮件 令牌",
      icon: Settings,
      run: () => router.push("/settings"),
    },
    {
      id: "act-new-channel",
      group: "快捷操作",
      label: "新建抓取通道",
      hint: "创建白名单与排程",
      keywords: "new create channel 新建 创建 通道",
      icon: Plus,
      run: () => router.push("/channels/new"),
    },
    {
      id: "act-theme",
      group: "快捷操作",
      label: `切换外观主题（当前：${ui.themePreference === "system" ? "跟随系统" : ui.themePreference === "dark" ? "深色" : "浅色"}）`,
      hint: "浅色 / 深色 / 跟随系统",
      keywords: "theme dark light 主题 浅色 深色 暗黑",
      icon: ui.resolvedTheme === "dark" ? Sun : Moon,
      run: () => ui.cycleTheme(),
    },
  ];

  for (const ch of workspace.channels) {
    list.push({
      id: `ch-open-${ch.id}`,
      group: "打开通道",
      label: ch.name,
      hint: `${ch.source_count} 个会话 · ${ch.enabled ? "运行中" : "已暂停"}`,
      keywords: `${ch.name} ${ch.slug} channel 通道 阅读`,
      icon: Radio,
      run: () => router.push(`/channels/${ch.id}`),
    });
    list.push({
      id: `ch-run-${ch.id}`,
      group: "立即抓取",
      label: `立即抓取 · ${ch.name}`,
      hint: `触发一次手动归档`,
      keywords: `run trigger sync 抓取 ${ch.name} ${ch.slug}`,
      icon: Play,
      run: async () => {
        try {
          await api(`/channels/${ch.id}/run`, { method: "POST" });
          ui.success(`已触发抓取「${ch.name}」`, "可在运行监控中查看进度与日志");
          void workspace.refreshChannels();
        } catch (e) {
          ui.error("触发抓取失败", (e as Error).message);
        }
      },
    });
  }
  return list;
});

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  if (!q) return items.value.slice(0, 12);
  return items.value
    .filter((item) => `${item.label} ${item.hint || ""} ${item.keywords}`.toLowerCase().includes(q))
    .slice(0, 12);
});

watch(filtered, () => {
  activeIndex.value = 0;
});

watch(
  () => ui.commandOpen,
  async (open) => {
    if (open) {
      query.value = "";
      activeIndex.value = 0;
      void workspace.ensureChannels();
      await nextTick();
      inputRef.value?.focus();
    }
  },
);

async function execute(item: PaletteItem) {
  ui.closeCommand();
  await item.run();
}

function onGlobalKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    ui.toggleCommand();
    return;
  }
  if (!ui.commandOpen) return;
  if (event.key === "Escape") {
    event.preventDefault();
    ui.closeCommand();
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    if (filtered.value.length) {
      activeIndex.value = (activeIndex.value + 1) % filtered.value.length;
    }
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    if (filtered.value.length) {
      activeIndex.value = (activeIndex.value - 1 + filtered.value.length) % filtered.value.length;
    }
  } else if (event.key === "Enter") {
    const target = filtered.value[activeIndex.value];
    if (target) {
      event.preventDefault();
      void execute(target);
    }
  }
}

onMounted(() => window.addEventListener("keydown", onGlobalKeydown));
onUnmounted(() => window.removeEventListener("keydown", onGlobalKeydown));
</script>

<template>
  <Transition name="fade">
    <div
      v-if="ui.commandOpen"
      class="fixed inset-0 z-[75] flex items-start justify-center bg-black/50 px-4 pt-[12vh] backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label="快捷命令面板"
      @click.self="ui.closeCommand()"
    >
      <div class="w-full max-w-lg overflow-hidden rounded-2xl border border-line bg-elevated shadow-modal">
        <div class="flex items-center gap-2.5 border-b border-line px-3.5 py-3">
          <Search class="h-4 w-4 shrink-0 text-ink-3" />
          <input
            ref="inputRef"
            v-model="query"
            class="w-full bg-transparent text-sm text-ink placeholder:text-ink-3 focus:outline-none"
            placeholder="跳转页面、搜索通道或执行抓取操作..."
          />
          <kbd class="wa-kbd">ESC</kbd>
        </div>

        <div class="max-h-80 overflow-y-auto p-1.5 scroll-thin">
          <div v-if="!filtered.length" class="py-10 text-center text-xs text-ink-3">
            没有匹配的命令或通道
          </div>
          <button
            v-for="(item, idx) in filtered"
            :key="item.id"
            type="button"
            class="flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left transition-colors"
            :class="idx === activeIndex ? 'bg-accent/10 text-ink' : 'text-ink-2 hover:bg-subtle'"
            @mouseenter="activeIndex = idx"
            @click="execute(item)"
          >
            <component
              :is="item.icon"
              class="h-4 w-4 shrink-0"
              :class="idx === activeIndex ? 'text-accent' : 'text-ink-3'"
            />
            <div class="min-w-0 flex-1">
              <div class="truncate text-xs font-medium text-ink">{{ item.label }}</div>
              <div v-if="item.hint" class="truncate text-[11px] text-ink-3">{{ item.hint }}</div>
            </div>
            <span class="shrink-0 text-[10px] text-ink-3">{{ item.group }}</span>
            <ArrowRight v-if="idx === activeIndex" class="h-3.5 w-3.5 shrink-0 text-accent" />
          </button>
        </div>

        <div class="flex items-center justify-between border-t border-line bg-subtle/60 px-3.5 py-2 text-[11px] text-ink-3">
          <div class="flex items-center gap-3">
            <span class="inline-flex items-center gap-1"><kbd class="wa-kbd">↑↓</kbd> 选择</span>
            <span class="inline-flex items-center gap-1"><kbd class="wa-kbd">↵</kbd> 执行</span>
          </div>
          <span>WeChat Archive</span>
        </div>
      </div>
    </div>
  </Transition>
</template>
