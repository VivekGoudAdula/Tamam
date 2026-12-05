/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#070D1F",
          900: "#0B1530",
          800: "#12204A",
        },
        royal: "#2B3F8F",
        gold: {
          700: "#8E6D24",
          500: "#C9A24B",
          300: "#E4CB8A",
        },
        ivory: "#FAF7F0",
        sand: "#F1EBDD",
        line: "#E7E1D3",
        ink: "#14182B",
        muted: "#5B6178",
        success: "#1F8A5B",
        warning: "#B7791F",
        danger: "#B3261E",
      },
      fontFamily: {
        display: ['"Cormorant Garamond"', "Georgia", "serif"],
        sans: [
          '"Manrope"',
          '"IBM Plex Sans Arabic"',
          '"Noto Sans Devanagari"',
          "system-ui",
          "sans-serif",
        ],
        arabic: ['"IBM Plex Sans Arabic"', '"Manrope"', "sans-serif"],
        devanagari: ['"Noto Sans Devanagari"', '"Manrope"', "sans-serif"],
      },
      boxShadow: {
        royal: "0 12px 32px -12px rgba(7, 13, 31, 0.16)",
        "royal-lg": "0 20px 48px -16px rgba(7, 13, 31, 0.28)",
      },
    },
  },
  plugins: [],
};
