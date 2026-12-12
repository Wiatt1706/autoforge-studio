/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        blue: {
          50: '#edf8f4', 100: '#d6f1e8', 200: '#b1e4d6', 300: '#80cfbe',
          400: '#48b29f', 500: '#15947f', 600: '#087664', 700: '#075f54',
          800: '#094d45', 900: '#0b3e3a', 950: '#042c28',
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
