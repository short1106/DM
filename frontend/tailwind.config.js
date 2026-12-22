/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#0e0b14',
        panel: '#17111f',
        raised: '#1f192a',
        line: '#342a45',
        chalk: '#f6f3fa',
        mist: '#b3a9c4',
        accent: '#d65cff',
        glow: '#e59bff',
        deep: '#1f0d33',
        alert: '#ff8f7a',
      },
      fontFamily: {
        sans: ['"Figtree Variable"', 'system-ui', 'sans-serif'],
        brand: ['Montserrat', 'system-ui', 'sans-serif'],
        display: ['"Bricolage Grotesque Variable"', 'system-ui', 'sans-serif'],
      },
    },
  },
};
