/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        ink: '#0d1518',
        panel: '#132025',
        raised: '#1c2d33',
        line: '#29404a',
        chalk: '#eef3f1',
        mist: '#9bb0b3',
        accent: '#ffb13d',
        alert: '#ff8f7a',
      },
      fontFamily: {
        sans: ['"Figtree Variable"', 'system-ui', 'sans-serif'],
        display: ['"Bricolage Grotesque Variable"', 'system-ui', 'sans-serif'],
      },
    },
  },
};
