<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import { LayoutDashboard, ListChecks, LogOut, Menu, MessageSquare, Moon, Radio, Settings, Sun } from "lucide-vue-next";
import { useAuth } from "../stores/auth";

const auth = useAuth();
const route = useRoute();
const router = useRouter();
const drawer = ref(false);
const dark = ref(false);

const nav = [
  { to: "/dashboard", label: "概览", icon: LayoutDashboard },
  { to: "/channels", label: "通道", icon: Radio },
  { to: "/runs", label: "运行记录", icon: ListChecks },
  { to: "/settings", label: "设置", icon: Settings },
];

const title = computed(() => {
  if (route.path.startsWith("/channels/new")) return "新建通道";
  if (route.path.includes("/edit")) return "编辑通道";
  if (route.path.startsWith("/channels/")) return "通道详情";
  if (route.path.startsWith("/channels")) return "通道";
  if (route.path.startsWith("/runs")) return "运行记录";
  if (route.path.startsWith("/settings")) return "设置";
  return "概览";
});

function applyTheme(value: boolean) {
  dark.value = value;
  document.documentElement.dataset.theme = value ? "wechat-dark" : "wechat";
  localStorage.setItem("wechat-archive-theme", value ? "dark" : "light");
}

onMounted(() => applyTheme(localStorage.getItem("wechat-archive-theme") === "dark"));

async function logout() {
  try {
    await auth.logout();
    router.push("/login");
  } catch (e) {
    alert(`退出失败：${(e as Error).message}`);
  }
}
</script>

<template>
  <div class="drawer lg:drawer-open">
    <input id="app-drawer" v-model="drawer" type="checkbox" class="drawer-toggle" />
    <div class="drawer-content flex min-h-screen flex-col">
      <header class="sticky top-0 z-30 border-b border-base-300/70 bg-base-100/85 backdrop-blur">
        <div class="flex h-14 items-center gap-3 px-4 lg:px-8">
          <label for="app-drawer" class="btn btn-ghost btn-square btn-sm lg:hidden">
            <Menu class="h-5 w-5" />
          </label>
          <h1 class="text-base font-semibold">{{ title }}</h1>
          <div class="flex-1" />
          <button class="btn btn-ghost btn-circle btn-sm" :title="dark ? '切换浅色' : '切换深色'" @click="applyTheme(!dark)">
            <Sun v-if="dark" class="h-4 w-4" />
            <Moon v-else class="h-4 w-4" />
          </button>
          <div class="dropdown dropdown-end">
            <div tabindex="0" role="button" class="btn btn-ghost btn-sm gap-2">
              <div class="avatar placeholder">
                <div class="w-7 rounded-full bg-primary text-primary-content">
                  <span class="text-xs">{{ auth.user?.username?.slice(0, 1).toUpperCase() }}</span>
                </div>
              </div>
              <span class="hidden sm:inline">{{ auth.user?.username }}</span>
            </div>
            <ul tabindex="0" class="dropdown-content menu z-40 mt-2 w-40 rounded-box bg-base-100 p-2 shadow">
              <li><button @click="logout"><LogOut class="h-4 w-4" />退出登录</button></li>
            </ul>
          </div>
        </div>
      </header>

      <main class="flex-1 px-4 py-6 lg:px-8">
        <RouterView />
      </main>
    </div>

    <div class="drawer-side z-40">
      <label for="app-drawer" class="drawer-overlay" />
      <aside class="flex min-h-full w-64 flex-col border-r border-base-300 bg-base-100">
        <div class="flex h-16 items-center gap-3 px-5">
          <div class="flex h-9 w-9 items-center justify-center rounded-xl bg-primary text-primary-content shadow-lg shadow-primary/20">
            <MessageSquare class="h-5 w-5" />
          </div>
          <div>
            <div class="text-sm font-semibold">微信归档</div>
            <div class="text-[11px] text-base-content/50">WeChat Archive</div>
          </div>
        </div>
        <nav class="flex-1 space-y-1 px-3 py-3">
          <RouterLink
            v-for="item in nav"
            :key="item.to"
            :to="item.to"
            class="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm transition hover:bg-base-200"
            :class="route.path.startsWith(item.to) ? 'bg-primary/10 font-medium text-primary' : 'text-base-content/75'"
            @click="drawer = false"
          >
            <component :is="item.icon" class="h-4 w-4" />
            {{ item.label }}
          </RouterLink>
        </nav>
        <div class="border-t border-base-300 p-4 text-[11px] leading-relaxed text-base-content/45">
          数据仅在本机处理<br />默认不采集，需启用通道
        </div>
      </aside>
    </div>
  </div>
</template>
