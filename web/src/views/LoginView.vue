<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { MessageSquare } from "lucide-vue-next";
import { useAuth } from "../stores/auth";

const auth = useAuth();
const router = useRouter();
const username = ref("admin");
const password = ref("");
const error = ref("");
const loading = ref(false);

async function submit() {
  error.value = "";
  loading.value = true;
  try {
    await auth.login(username.value, password.value);
    await router.push("/dashboard");
  } catch (e) {
    error.value = (e as Error).message === "UNAUTHORIZED" ? "账号或密码错误" : (e as Error).message;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="flex min-h-screen items-center justify-center bg-gradient-to-br from-base-200 via-base-100 to-base-200 px-4">
    <div class="w-full max-w-sm">
      <div class="mb-8 flex flex-col items-center gap-3 text-center">
        <div class="flex h-14 w-14 items-center justify-center rounded-2xl bg-primary text-primary-content shadow-xl shadow-primary/25">
          <MessageSquare class="h-7 w-7" />
        </div>
        <div>
          <h1 class="text-xl font-semibold">微信归档</h1>
          <p class="mt-1 text-sm text-base-content/55">登录后管理通道、查看归档消息</p>
        </div>
      </div>
      <form class="card border border-base-300 bg-base-100 shadow-xl" @submit.prevent="submit">
        <div class="card-body gap-4">
          <label class="form-control">
            <span class="label-text mb-1 text-xs text-base-content/60">管理员账号</span>
            <input v-model="username" class="input input-bordered" autocomplete="username" />
          </label>
          <label class="form-control">
            <span class="label-text mb-1 text-xs text-base-content/60">密码</span>
            <input v-model="password" type="password" class="input input-bordered" autocomplete="current-password" />
          </label>
          <div v-if="error" class="alert alert-error py-2 text-sm">{{ error }}</div>
          <button class="btn btn-primary mt-2" :disabled="loading || !password">
            <span v-if="loading" class="loading loading-spinner loading-sm" />
            登录
          </button>
          <p class="text-center text-[11px] text-base-content/40">账号密码来自服务器 .env 配置</p>
        </div>
      </form>
    </div>
  </div>
</template>
