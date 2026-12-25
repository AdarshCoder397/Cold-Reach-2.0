/** @type {import('tailwindcss').Config} */
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`
const neutral = Object.fromEntries(
  [50, 100, 200, 300, 400, 500, 600, 700, 800, 900].map((n) => [n, v('n' + n)]))
// Jace Haus green. Older screens say "indigo" or "blue"; both mean the brand here.
const brand = {
  50: v('b50'), 100: v('b100'), 200: v('b200'), 300: '#8fbfae', 400: '#4f9a83', 500: '#26705d',
  600: '#144a3e', 700: v('b700'), 800: v('b800'), 900: v('b900'),
}
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: { slate: neutral, gray: neutral, indigo: brand, violet: brand, purple: brand, blue: brand, sky: brand },
      fontFamily: { sans: ['"Manrope Variable"', 'system-ui', 'sans-serif'] },
    },
  },
  plugins: [],
}
