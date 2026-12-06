import { createRouter, createWebHistory } from "vue-router";
import { useAuth } from "./stores/auth";
import AppShell from "./layouts/AppShell.vue";
import LoginView from "./views/LoginView.vue";
import DashboardView from "./views/DashboardView.vue";
import ChannelsView from "./views/ChannelsView.vue";
import ChannelEditorView from "./views/ChannelEditorView.vue";
import ChannelDetailView from "./views/ChannelDetailView.vue";
import RunsView from "./views/RunsView.vue";
import SettingsView from "./views/SettingsView.vue";

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/login", component: LoginView, meta: { public: true, title: "登录" } },
    {
      path: "/",
      component: AppShell,
      children: [
        { path: "", redirect: "/dashboard" },
        { path: "dashboard", component: DashboardView, meta: { title: "总览", viewKey: "dashboard" } },
        { path: "channels", component: ChannelsView, meta: { title: "通道", viewKey: "channels" } },
        {
          path: "channels/new",
          component: ChannelEditorView,
          meta: { title: "新建通道", viewKey: "channel-editor" },
        },
        {
          path: "channels/:id/edit",
          component: ChannelEditorView,
          meta: { title: "编辑通道", viewKey: "channel-editor" },
        },
        {
          path: "channels/:id",
          component: ChannelDetailView,
          meta: { title: "通道工作台", fullHeight: true, viewKey: "channel-detail" },
        },
        {
          path: "runs",
          component: RunsView,
          meta: { title: "运行监控", fullHeight: true, viewKey: "runs" },
        },
        { path: "settings", component: SettingsView, meta: { title: "系统设置", viewKey: "settings" } },
      ],
    },
  ],
});

router.beforeEach(async (to) => {
  const auth = useAuth();
  if (!auth.ready) await auth.me();
  if (!to.meta.public && !auth.user) return "/login";
  if (to.path === "/login" && auth.user) return "/dashboard";
});

export default router;
