/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        blue: {
          50: '#f0f6ff', 100: '#e1ebff', 200: '#bbd3ff', 300: '#94baff',
          400: '#649aff', 500: '#4879ff', 600: '#365ce5', 700: '#2542be',
          800: '#203c98', 900: '#19296c', 950: '#121c42',
        },
        // Mapped cleanly to Google Material 3 Light neutral surfaces
        obsidian: {
          950: '#F4F6F9',
          900: '#FFFFFF',
          850: '#F8FAFC',
          800: '#F1F3F4',
          700: '#E2E8F0',
        },
        gblue: {
          50: '#E8F0FE',
          100: '#D2E3FC',
          500: '#1A73E8',
          600: '#1557B0',
          700: '#174EA6',
        },
      },
      fontFamily: {
        sans: [
          '"HarmonyOS Sans SC"',
          '"MiSans"',
          '"PingFang SC"',
          '"Hiragino Sans GB"',
          '"Microsoft YaHei UI"',
          '"Inter"',
          'system-ui',
          '-apple-system',
          'sans-serif',
        ],
        mono: ['"JetBrains Mono"', '"Cascadia Mono"', '"SFMono-Regular"', 'Consolas', 'monospace'],
      },
      boxShadow: {
        xs: '0 1px 2px rgba(0, 0, 0, 0.04)',
        glass: '0 1px 2px rgba(15, 23, 42, 0.05), 0 4px 14px -2px rgba(15, 23, 42, 0.05)',
        'glass-lg': '0 12px 32px -4px rgba(15, 23, 42, 0.12), 0 2px 8px rgba(15, 23, 42, 0.06)',
        'btn-primary': '0 1px 2px rgba(26, 115, 232, 0.25), 0 1px 3px 1px rgba(26, 115, 232, 0.12)',
      },
    },
  },
  plugins: [],
}
