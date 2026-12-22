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
        // Card edges on the #f4f7f6 page: slate-200 disappears against it.
        line: {
          DEFAULT: "#d3ddd9",
          strong: "#bccac4",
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
        card: "0 1px 2px rgba(7, 17, 15, 0.05), 0 8px 24px -12px rgba(7, 17, 15, 0.12)",
        "card-hover": "0 2px 4px rgba(7, 17, 15, 0.06), 0 16px 32px -14px rgba(7, 17, 15, 0.18)",
      },
    },
  },
  plugins: [],
} satisfies Config;
