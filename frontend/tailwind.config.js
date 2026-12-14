/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        display: ['Outfit', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
        sans: ['Inter', 'sans-serif'],
      },
      colors: {
        brand: {
          50: '#e6f0ff',
          100: '#cce1ff',
          200: '#00d2ff', // Electric Cyan
          300: '#3a86ff', // Deep Cobalt
          400: '#8338ec', // Neon Purple
          500: '#ff006e', // Hot Pink
          600: '#bd00ff', // Vivid Violet
          700: '#691e9f',
          800: '#3a0ca3',
          900: '#1a0033',
        },
        surface: {
          900: '#030305', // Deep Void Black
          800: '#0a0a0f', // Very dark slate
          700: '#11111a', // Dark slate
          600: '#1c1c28', // Medium dark
          500: '#2a2a3e', // Lighter surface
          400: '#4a4a6a', // Border / subtle text
        },
      },
      boxShadow: {
        'glass': '0 8px 32px 0 rgba(0, 0, 0, 0.36)',
        'glass-hover': '0 10px 40px -10px rgba(0, 210, 255, 0.15)',
        'cyan-glow': '0 0 15px rgba(0, 210, 255, 0.15)',
        'cyan-glow-hover': '0 0 25px rgba(0, 210, 255, 0.5)',
        'purple-glow': '0 0 15px rgba(131, 56, 236, 0.3)',
        'badge-glow': '0 0 10px rgba(255, 255, 255, 0.05)',
        'inner-glow': 'inset 0 0 20px rgba(0, 0, 0, 0.5)',
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'glow-cyan': 'glowCyan 4s ease-in-out infinite',
        'glow-purple': 'glowPurple 4s ease-in-out infinite',
        'slide-in': 'slideIn 0.4s cubic-bezier(0.16, 1, 0.3, 1)',
        'fade-up': 'fadeUp 0.5s cubic-bezier(0.16, 1, 0.3, 1)',
        'float': 'float 6s ease-in-out infinite',
        'aurora': 'aurora 15s linear infinite',
      },
      keyframes: {
        glowCyan: {
          '0%, 100%': { boxShadow: '0 0 20px rgba(0, 210, 255, 0.1), inset 0 0 10px rgba(0, 210, 255, 0.05)' },
          '50%': { boxShadow: '0 0 40px rgba(0, 210, 255, 0.3), inset 0 0 20px rgba(0, 210, 255, 0.1)' },
        },
        glowPurple: {
          '0%, 100%': { boxShadow: '0 0 20px rgba(131, 56, 236, 0.1), inset 0 0 10px rgba(131, 56, 236, 0.05)' },
          '50%': { boxShadow: '0 0 40px rgba(131, 56, 236, 0.3), inset 0 0 20px rgba(131, 56, 236, 0.1)' },
        },
        slideIn: {
          from: { opacity: 0, transform: 'translateX(-10px)' },
          to: { opacity: 1, transform: 'translateX(0)' },
        },
        fadeUp: {
          from: { opacity: 0, transform: 'translateY(10px) scale(0.98)' },
          to: { opacity: 1, transform: 'translateY(0) scale(1)' },
        },
        float: {
          '0%, 100%': { transform: 'translateY(0)' },
          '50%': { transform: 'translateY(-5px)' },
        },
        aurora: {
          '0%': { backgroundPosition: '0% 50%' },
          '50%': { backgroundPosition: '100% 50%' },
          '100%': { backgroundPosition: '0% 50%' },
        }
      },
    },
  },
  plugins: [],
}
