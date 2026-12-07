/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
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
        sans: ['"Google Sans"', '"Inter"', '"PingFang SC"', '"Microsoft YaHei UI"', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', '"Roboto Mono"', 'Consolas', 'monospace'],
      },
      boxShadow: {
        glass: '0 1px 2px rgba(60, 64, 67, 0.08), 0 4px 16px -2px rgba(60, 64, 67, 0.06)',
        'glass-lg': '0 12px 36px -4px rgba(60, 64, 67, 0.16), 0 2px 8px rgba(60, 64, 67, 0.08)',
        'btn-primary': '0 1px 2px rgba(26, 115, 232, 0.25), 0 1px 3px 1px rgba(26, 115, 232, 0.12)',
      },
    },
  },
  plugins: [],
}
