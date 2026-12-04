/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      fontFamily: { sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"], mono: ["JetBrains Mono", "ui-monospace", "monospace"] },
      colors: {
        navy: { 950: "#0b1220", 900: "#0f172a", 850: "#131c31", 800: "#1e293b", 700: "#334155" },
        brand: { 50: "#eef6ff", 100: "#d9eaff", 500: "#2f7bf5", 600: "#1f63db", 700: "#1a4fb0" },
      },
      boxShadow: { card: "0 1px 2px rgba(15,23,42,.06), 0 1px 3px rgba(15,23,42,.08)" },
    },
  },
  plugins: [],
};
