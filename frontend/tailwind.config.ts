import type { Config } from "tailwindcss";

/**
 * One palette for the landing page and the app.
 * forest: the dark surfaces (sidebar, hero, dark mode).
 * accent: the single green highlight on dark surfaces; `ink` is the text on it.
 * In light mode the primary action is forest-800 and highlights use emerald.
 */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Manrope Variable", "Manrope", "Avenir Next", "Inter", "ui-sans-serif", "system-ui", "sans-serif"],
      },
      colors: {
        forest: {
          950: "#07110f",
          900: "#0d1b18",
          850: "#102e27",
          800: "#173b33",
          700: "#245447",
        },
        accent: {
          DEFAULT: "#34d399",
          hover: "#6ee7b7",
          strong: "#10b981",
          ink: "#03241b",
        },
      },
      boxShadow: {
        glow: "0 24px 80px rgba(16, 185, 129, 0.18)",
      },
    },
  },
  plugins: [],
} satisfies Config;
