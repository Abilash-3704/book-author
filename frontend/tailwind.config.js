/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans:  ['Inter', 'system-ui', 'sans-serif'],
        serif: ['Lora', 'Georgia', 'serif'],
      },
      colors: {
        page:    '#09090f',
        card:    '#12121e',
        border:  '#252540',
        amber:   { DEFAULT: '#c8902a', light: '#e8a838' },
        ink:     { 1: '#e8e2d6', 2: '#8a8595', 3: '#55535f' },
        success: '#4db374',
        warning: '#e89038',
        danger:  '#cc5555',
      },
      animation: {
        'pulse-slow': 'pulse 2.5s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'slide-up':   'slideUp 0.4s ease forwards',
        'fade-in':    'fadeIn 0.5s ease forwards',
      },
      keyframes: {
        slideUp: {
          '0%':   { opacity: 0, transform: 'translateY(12px)' },
          '100%': { opacity: 1, transform: 'translateY(0)' },
        },
        fadeIn: {
          '0%':   { opacity: 0 },
          '100%': { opacity: 1 },
        },
      },
    },
  },
  plugins: [],
}
