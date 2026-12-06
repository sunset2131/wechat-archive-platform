/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ["selector", '[data-theme="dark"]'],
  content: ["./index.html", "./src/**/*.{vue,js,ts}"],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          '"HarmonyOS Sans SC"',
          '"MiSans"',
          '"PingFang SC"',
          '"Noto Sans SC"',
          '"Microsoft YaHei UI"',
          '"Microsoft YaHei"',
          "system-ui",
          "-apple-system",
          "sans-serif",
        ],
        display: [
          '"HarmonyOS Sans SC"',
          '"MiSans"',
          '"PingFang SC"',
          '"Noto Sans SC"',
          '"Microsoft YaHei UI"',
          "system-ui",
          "sans-serif",
        ],
        mono: [
          '"JetBrains Mono"',
          '"Cascadia Code"',
          '"Fira Code"',
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Consolas",
          "monospace",
        ],
      },
      colors: {
        /* Material Design 3 Core Color Roles */
        primary: "rgb(var(--md-primary) / <alpha-value>)",
        "on-primary": "rgb(var(--md-on-primary) / <alpha-value>)",
        "primary-container": "rgb(var(--md-primary-container) / <alpha-value>)",
        "on-primary-container": "rgb(var(--md-on-primary-container) / <alpha-value>)",

        secondary: "rgb(var(--md-secondary) / <alpha-value>)",
        "on-secondary": "rgb(var(--md-on-secondary) / <alpha-value>)",
        "secondary-container": "rgb(var(--md-secondary-container) / <alpha-value>)",
        "on-secondary-container": "rgb(var(--md-on-secondary-container) / <alpha-value>)",

        tertiary: "rgb(var(--md-tertiary) / <alpha-value>)",
        "on-tertiary": "rgb(var(--md-on-tertiary) / <alpha-value>)",
        "tertiary-container": "rgb(var(--md-tertiary-container) / <alpha-value>)",
        "on-tertiary-container": "rgb(var(--md-on-tertiary-container) / <alpha-value>)",

        /* Material Design 3 Surface & Container Hierarchy */
        surface: "rgb(var(--md-surface) / <alpha-value>)",
        "surface-dim": "rgb(var(--md-surface-dim) / <alpha-value>)",
        "surface-bright": "rgb(var(--md-surface-bright) / <alpha-value>)",
        "surface-lowest": "rgb(var(--md-surface-container-lowest) / <alpha-value>)",
        "surface-low": "rgb(var(--md-surface-container-low) / <alpha-value>)",
        "surface-container": "rgb(var(--md-surface-container) / <alpha-value>)",
        "surface-high": "rgb(var(--md-surface-container-high) / <alpha-value>)",
        "surface-highest": "rgb(var(--md-surface-container-highest) / <alpha-value>)",

        "on-surface": "rgb(var(--md-on-surface) / <alpha-value>)",
        "on-surface-variant": "rgb(var(--md-on-surface-variant) / <alpha-value>)",
        outline: "rgb(var(--md-outline) / <alpha-value>)",
        "outline-variant": "rgb(var(--md-outline-variant) / <alpha-value>)",

        "inverse-surface": "rgb(var(--md-inverse-surface) / <alpha-value>)",
        "inverse-on-surface": "rgb(var(--md-inverse-on-surface) / <alpha-value>)",
        "inverse-primary": "rgb(var(--md-inverse-primary) / <alpha-value>)",
        scrim: "rgb(var(--md-scrim) / <alpha-value>)",

        /* Material Design 3 Semantic Status Roles */
        error: "rgb(var(--md-error) / <alpha-value>)",
        "on-error": "rgb(var(--md-on-error) / <alpha-value>)",
        "error-container": "rgb(var(--md-error-container) / <alpha-value>)",
        "on-error-container": "rgb(var(--md-on-error-container) / <alpha-value>)",

        success: "rgb(var(--md-success) / <alpha-value>)",
        "on-success": "rgb(var(--md-on-success) / <alpha-value>)",
        "success-container": "rgb(var(--md-success-container) / <alpha-value>)",
        "on-success-container": "rgb(var(--md-on-success-container) / <alpha-value>)",

        warning: "rgb(var(--md-warning) / <alpha-value>)",
        "on-warning": "rgb(var(--md-on-warning) / <alpha-value>)",
        "warning-container": "rgb(var(--md-warning-container) / <alpha-value>)",
        "on-warning-container": "rgb(var(--md-on-warning-container) / <alpha-value>)",

        info: "rgb(var(--md-info) / <alpha-value>)",
        "on-info": "rgb(var(--md-on-info) / <alpha-value>)",
        "info-container": "rgb(var(--md-info-container) / <alpha-value>)",
        "on-info-container": "rgb(var(--md-on-info-container) / <alpha-value>)",
      },
      borderRadius: {
        "m3-xs": "4px",
        "m3-sm": "8px",
        "m3-md": "12px",
        "m3-lg": "16px",
        "m3-xl": "24px",
        "m3-2xl": "28px",
      },
      boxShadow: {
        "m3-1":
          "0 1px 2px 0 rgb(var(--md-shadow) / 0.14), 0 1px 3px 1px rgb(var(--md-shadow) / 0.08)",
        "m3-2":
          "0 1px 2px 0 rgb(var(--md-shadow) / 0.16), 0 2px 6px 2px rgb(var(--md-shadow) / 0.10)",
        "m3-3":
          "0 4px 8px 3px rgb(var(--md-shadow) / 0.12), 0 1px 3px 0 rgb(var(--md-shadow) / 0.18)",
        "m3-4":
          "0 8px 16px 4px rgb(var(--md-shadow) / 0.14), 0 2px 6px 0 rgb(var(--md-shadow) / 0.20)",
      },
      transitionTimingFunction: {
        "m3-standard": "cubic-bezier(0.2, 0, 0, 1)",
        "m3-emphasized": "cubic-bezier(0.2, 0, 0, 1)",
        "m3-spring": "cubic-bezier(0.28, 1.18, 0.42, 1)",
        "m3-decelerate": "cubic-bezier(0.05, 0.7, 0.1, 1)",
      },
    },
  },
  plugins: [],
};
