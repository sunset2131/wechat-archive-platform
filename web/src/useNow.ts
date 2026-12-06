import { onUnmounted, ref } from "vue";

/** Shared clock for relative hints; refresh every 30 seconds while mounted. */
export function useNow(intervalMs = 30_000) {
  const now = ref(Date.now());
  const timer = window.setInterval(() => {
    now.value = Date.now();
  }, intervalMs);
  onUnmounted(() => window.clearInterval(timer));
  return now;
}
