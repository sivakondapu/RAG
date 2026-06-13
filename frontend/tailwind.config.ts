import type { Config } from "tailwindcss";

export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["IBM Plex Mono", "ui-monospace", "monospace"],
      },
      colors: {
        brand: {
          50: "#ecfdf5",
          100: "#d1fae5",
          200: "#a7f3d0",
          300: "#6ee7b7",
          400: "#34d399",
          500: "#10b981",
          600: "#059669",
          700: "#047857",
          800: "#065f46",
          900: "#064e3b",
        },
        teal: {
          400: "#2dd4bf",
          500: "#14b8a6",
          600: "#0d9488",
        },
      },
      backgroundImage: {
        "gradient-brand": "linear-gradient(135deg, #10b981 0%, #14b8a6 100%)",
        "gradient-blue": "linear-gradient(135deg, #3b82f6 0%, #6366f1 100%)",
        "gradient-amber": "linear-gradient(135deg, #f59e0b 0%, #ef4444 100%)",
        "mesh-light":
          "radial-gradient(at 40% 20%, rgba(16,185,129,0.06) 0px, transparent 50%), radial-gradient(at 80% 0%, rgba(20,184,166,0.05) 0px, transparent 50%), radial-gradient(at 0% 50%, rgba(59,130,246,0.04) 0px, transparent 50%)",
        "mesh-dark":
          "radial-gradient(at 40% 20%, rgba(16,185,129,0.08) 0px, transparent 50%), radial-gradient(at 80% 0%, rgba(20,184,166,0.06) 0px, transparent 50%)",
      },
      boxShadow: {
        card: "0 1px 3px rgba(0,0,0,0.05), 0 1px 2px rgba(0,0,0,0.04)",
        "card-md": "0 4px 16px rgba(0,0,0,0.07)",
        "card-lg": "0 8px 32px rgba(0,0,0,0.08)",
        glow: "0 0 24px rgba(16,185,129,0.25)",
        "glow-sm": "0 0 12px rgba(16,185,129,0.18)",
        "glow-blue": "0 0 24px rgba(59,130,246,0.25)",
        "inner-brand": "inset 0 0 0 1px rgba(16,185,129,0.3)",
      },
      animation: {
        "pulse-slow": "pulse 3s cubic-bezier(0.4,0,0.6,1) infinite",
        shimmer: "shimmer 1.8s ease-in-out infinite",
        "fade-in": "fadeIn 0.3s ease-out",
        "slide-up": "slideUp 0.3s ease-out",
        "slide-in-left": "slideInLeft 0.25s ease-out",
        float: "float 3s ease-in-out infinite",
        "spin-slow": "spin 4s linear infinite",
        blink: "blink 1s step-end infinite",
      },
      keyframes: {
        shimmer: {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
        fadeIn: {
          "0%": { opacity: "0" },
          "100%": { opacity: "1" },
        },
        slideUp: {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        slideInLeft: {
          "0%": { opacity: "0", transform: "translateX(-8px)" },
          "100%": { opacity: "1", transform: "translateX(0)" },
        },
        float: {
          "0%, 100%": { transform: "translateY(0)" },
          "50%": { transform: "translateY(-6px)" },
        },
        blink: {
          "0%, 100%": { opacity: "1" },
          "50%": { opacity: "0" },
        },
      },
      borderRadius: {
        xl: "0.875rem",
        "2xl": "1rem",
        "3xl": "1.25rem",
      },
    },
  },
  plugins: [],
} satisfies Config;
