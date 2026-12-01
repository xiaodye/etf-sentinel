import { heroui } from "@heroui/react";

/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
    "./node_modules/@heroui/theme/dist/**/*.{js,ts,jsx,tsx}",
    "./node_modules/@heroui/*/dist/**/*.{js,ts,jsx,tsx}",
    "./node_modules/@heroui/**/node_modules/@heroui/*/dist/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: [
          "-apple-system",
          "BlinkMacSystemFont",
          '"SF Pro Text"',
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei"',
          "sans-serif",
        ],
        mono: [
          '"JetBrains Mono"',
          '"SF Mono"',
          '"IBM Plex Mono"',
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "monospace",
        ],
      },
      colors: {
        ashare: {
          up: "#e5484d",
          down: "#4cc38a",
        },
      },
    },
  },
  darkMode: "class",
  plugins: [
    heroui({
      themes: {
        dark: {
          colors: {
            background: "#141415",
            foreground: "#ededed",
            divider: "rgba(237, 237, 237, 0.08)",
            content1: "#19191b",
            content2: "#232325",
            content3: "#2c2c30",
            content4: "#35353a",
            default: {
              50: "#19191b",
              100: "#232325",
              200: "#2e2e32",
              300: "#3f3f46",
              400: "#85858b",
              500: "#a1a1a6",
              600: "#c4c4c9",
              700: "#dcdce0",
              800: "#ededed",
              900: "#fafafa",
              DEFAULT: "#232325",
              foreground: "#ededed",
            },
            primary: {
              DEFAULT: "#ededed",
              foreground: "#141415",
            },
            danger: {
              DEFAULT: "#e5484d",
              foreground: "#ffffff",
            },
            success: {
              DEFAULT: "#4cc38a",
              foreground: "#0f0f10",
            },
            warning: {
              DEFAULT: "#e5a93c",
              foreground: "#141415",
            },
          },
        },
        light: {
          colors: {
            background: "#fafafa",
            foreground: "#171717",
            divider: "rgba(23, 23, 23, 0.08)",
            content1: "#ffffff",
            content2: "#f4f4f5",
            content3: "#e4e4e7",
            content4: "#d4d4d8",
            default: {
              50: "#ffffff",
              100: "#f4f4f5",
              200: "#e4e4e7",
              300: "#d4d4d8",
              400: "#737373",
              500: "#525252",
              600: "#3f3f46",
              700: "#27272a",
              800: "#171717",
              900: "#09090b",
              DEFAULT: "#f4f4f5",
              foreground: "#171717",
            },
            primary: {
              DEFAULT: "#171717",
              foreground: "#fafafa",
            },
            danger: {
              DEFAULT: "#dc2626",
              foreground: "#ffffff",
            },
            success: {
              DEFAULT: "#16a34a",
              foreground: "#ffffff",
            },
            warning: {
              DEFAULT: "#d97706",
              foreground: "#ffffff",
            },
          },
        },
      },
    }),
  ],
};
