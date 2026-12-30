/** @type {import('tailwindcss').Config} */
export default {
  darkMode: ['class'],
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
        serif: ['"Source Serif 4"', 'Georgia', 'Cambria', '"Times New Roman"', 'serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
      },
      colors: {
        border: '#E5E7EB',
        'border-strong': '#CBD5E1',
        input: '#E5E7EB',
        ring: '#4F46E5',
        background: '#F7F8FA',
        surface: '#FFFFFF',
        foreground: '#111827',
        'text-secondary': '#475569',
        'text-muted': '#64748B',
        primary: {
          DEFAULT: '#4F46E5',
          hover: '#4338CA',
          subtle: '#EEF2FF',
          foreground: '#FFFFFF',
        },
        secondary: {
          DEFAULT: '#F1F5F9',
          foreground: '#111827',
        },
        muted: {
          DEFAULT: '#F1F5F9',
          foreground: '#64748B',
        },
        accent: {
          DEFAULT: '#EEF2FF',
          foreground: '#3730A3',
        },
        card: {
          DEFAULT: '#FFFFFF',
          foreground: '#111827',
        },
        critical: '#DC2626',
        high: '#EA580C',
        warning: '#D97706',
        success: '#059669',
        info: '#2563EB',
      },
      borderRadius: {
        lg: '10px',
        md: '8px',
        sm: '6px',
      },
    },
  },
  plugins: [],
};
