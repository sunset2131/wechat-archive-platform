<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  ArrowRight,
  LayoutDashboard,
  ListChecks,
  Moon,
  Palette,
  Play,
  Plus,
  Radio,
  Search,
  Settings,
  Sun,
} from "lucide-vue-next";
import { api } from "../../api";
import { COLOR_SEED_OPTIONS, useUi } from "../../stores/ui";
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
      group: "导航",
      label: "前往归档总览",
      hint: "/dashboard",
      keywords: "dashboard overview 总览 首页 统计",
      icon: LayoutDashboard,
      run: () => router.push("/dashboard"),
    },
    {
      id: "nav-channels",
      group: "导航",
      label: "前往通道目录",
      hint: "/channels",
      keywords: "channels 通道 列表 白名单",
      icon: Radio,
      run: () => router.push("/channels"),
    },
    {
      id: "nav-runs",
      group: "导航",
      label: "前往运行监控",
      hint: "/runs",
      keywords: "runs logs 运行 记录 日志 监控",
      icon: ListChecks,
      run: () => router.push("/runs"),
    },
    {
      id: "nav-settings",
      group: "导航",
      label: "前往系统设置",
      hint: "/settings",
      keywords: "settings smtp token 设置 邮件 令牌 快照",
      icon: Settings,
      run: () => router.push("/settings"),
    },
    {
      id: "act-new-channel",
      group: "操作",
      label: "新建归档通道",
      hint: "配置白名单会话与采集排程",
      keywords: "new create channel 新建 创建 通道",
      icon: Plus,
      run: () => router.push("/channels/new"),
    },
    {
      id: "act-theme",
      group: "外观",
      label: `切换明暗模式（当前：${
        ui.themePreference === "system"
          ? "跟随系统"
          : ui.themePreference === "dark"
            ? "深色"
            : "浅色"
      }）`,
      hint: "在浅色、深色与跟随系统间切换",
      keywords: "theme dark light 主题 浅色 深色 暗黑",
      icon: ui.resolvedTheme === "dark" ? Sun : Moon,
      run: () => ui.cycleTheme(),
    },
  ];

  for (const seed of COLOR_SEED_OPTIONS) {
    if (seed.id !== ui.colorSeed) {
      list.push({
        id: `seed-${seed.id}`,
        group: "色彩主题",
        label: `切换配色方案：${seed.label}`,
        hint: seed.description,
        keywords: `color seed palette 配色 主题色 ${seed.label} ${seed.id}`,
        icon: Palette,
        run: () => {
          ui.setColorSeed(seed.id);
          ui.success(`已切换为「${seed.label}」配色`);
        },
      });
    }
  }

  for (const ch of workspace.orderedChannels) {
    list.push({
      id: `ch-open-${ch.id}`,
      group: ch.is_favorite ? "收藏通道" : "通道工作台",
      label: ch.name,
      hint: `${ch.is_favorite ? "已收藏 · " : ""}${ch.source_count} 个会话 · ${ch.enabled ? "排程启用中" : "已暂停"}`,
      keywords: `${ch.name} ${ch.slug} ${ch.is_favorite ? "favorite 收藏 置顶 " : ""}channel 通道 阅读`,
      icon: Radio,
      run: () => router.push(`/channels/${ch.id}`),
    });
    list.push({
      id: `ch-run-${ch.id}`,
      group: "立即抓取",
      label: `立即抓取 · ${ch.name}`,
      hint: "排队触发一次手动增量归档",
      keywords: `run trigger sync 抓取 ${ch.name} ${ch.slug}`,
      icon: Play,
      run: async () => {
        try {
          await api(`/channels/${ch.id}/run`, { method: "POST" });
          ui.success(`已触发抓取「${ch.name}」`, "可在运行监控查看进度与日志");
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
    .filter((item) =>
      `${item.label} ${item.hint || ""} ${item.keywords}`.toLowerCase().includes(q),
    )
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
  <Transition name="m3-fade">
    <div
      v-if="ui.commandOpen"
      class="fixed inset-0 z-[80] flex items-start justify-center bg-scrim/45 px-4 pt-[10vh] backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label="全局快捷命令"
      @click.self="ui.closeCommand()"
    >
      <div
        class="w-full max-w-xl overflow-hidden rounded-[28px] bg-surface-high text-on-surface shadow-m3-4"
      >
        <div class="flex items-center gap-3 border-b border-outline-variant/60 px-5 py-4">
          <Search class="h-5 w-5 shrink-0 text-primary" />
          <input
            ref="inputRef"
            v-model="query"
            class="w-full bg-transparent text-[15px] text-on-surface placeholder:text-on-surface-variant/70 focus:outline-none"
            placeholder="跳转页面、检索通道或执行立即抓取..."
          />
          <kbd class="md-kbd shrink-0">ESC</kbd>
        </div>

        <div class="max-h-[360px] space-y-1 overflow-y-auto p-2.5 scroll-thin">
          <div v-if="!filtered.length" class="py-12 text-center text-[13px] text-on-surface-variant">
            没有匹配的命令或归档通道
          </div>
          <button
            v-for="(item, idx) in filtered"
            :key="item.id"
            type="button"
            class="flex w-full items-center gap-3.5 rounded-[18px] px-3.5 py-2.5 text-left transition-all duration-150"
            :class="
              idx === activeIndex
                ? 'bg-secondary-container text-on-secondary-container'
                : 'text-on-surface hover:bg-on-surface/[0.06]'
            "
            @mouseenter="activeIndex = idx"
            @click="execute(item)"
          >
            <div
              class="flex h-9 w-9 shrink-0 items-center justify-center rounded-[12px]"
              :class="
                idx === activeIndex
                  ? 'bg-primary text-on-primary'
                  : 'bg-surface-lowest text-on-surface-variant'
              "
            >
              <component :is="item.icon" class="h-4 w-4" />
            </div>
            <div class="min-w-0 flex-1">
              <div class="truncate text-[13.5px] font-semibold">{{ item.label }}</div>
              <div
                v-if="item.hint"
                class="truncate text-[11.5px]"
                :class="
                  idx === activeIndex ? 'text-on-secondary-container/80' : 'text-on-surface-variant'
                "
              >
                {{ item.hint }}
              </div>
            </div>
            <span
              class="shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-semibold"
              :class="
                idx === activeIndex
                  ? 'bg-on-secondary-container/10 text-on-secondary-container'
                  : 'bg-surface-lowest text-on-surface-variant'
              "
            >
              {{ item.group }}
            </span>
            <ArrowRight v-if="idx === activeIndex" class="h-4 w-4 shrink-0 text-primary" />
          </button>
        </div>

        <div
          class="flex items-center justify-between border-t border-outline-variant/50 bg-surface-container px-5 py-2.5 text-[11.5px] text-on-surface-variant"
        >
          <div class="flex items-center gap-3.5">
            <span class="inline-flex items-center gap-1"><kbd class="md-kbd">↑↓</kbd> 移动</span>
            <span class="inline-flex items-center gap-1"><kbd class="md-kbd">↵</kbd> 执行</span>
          </div>
          <span class="font-medium">微信与中移办公归档 · 快捷面板</span>
        </div>
      </div>
    </div>
  </Transition>
</template>
