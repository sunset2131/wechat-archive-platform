/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{vue,js,ts}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"HarmonyOS Sans SC"', '"PingFang SC"', '"Microsoft YaHei"', "sans-serif"],
      },
    },
  },
  daisyui: {
    themes: [
      {
        wechat: {
          primary: "#07c160",
          "primary-content": "#ffffff",
          secondary: "#10b981",
          accent: "#6366f1",
          neutral: "#1f2937",
          "base-100": "#f7f8fa",
          "base-200": "#eef0f4",
          "base-300": "#e2e5eb",
          "base-content": "#1f2937",
          info: "#0ea5e9",
          success: "#07c160",
          warning: "#f59e0b",
          error: "#ef4444",
          "--rounded-box": "1rem",
          "--rounded-btn": "0.75rem",
          "--rounded-badge": "999px",
        },
      },
      {
        "wechat-dark": {
          primary: "#07c160",
          "primary-content": "#052e16",
          secondary: "#34d399",
          accent: "#818cf8",
          neutral: "#111827",
          "base-100": "#0f1115",
          "base-200": "#171a21",
          "base-300": "#232833",
          "base-content": "#e5e7eb",
          info: "#38bdf8",
          success: "#22c55e",
          warning: "#fbbf24",
          error: "#f87171",
          "--rounded-box": "1rem",
          "--rounded-btn": "0.75rem",
          "--rounded-badge": "999px",
        },
      },
    ],
  },
  plugins: [require("daisyui")],
};
