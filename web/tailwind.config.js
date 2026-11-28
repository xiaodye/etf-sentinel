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
      colors: {
        ashare: {
          up: "#ef4444",
          down: "#10b981",
        },
      },
    },
  },
  darkMode: "class",
  plugins: [heroui()],
};
