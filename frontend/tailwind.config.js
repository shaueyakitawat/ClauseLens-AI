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
        border: '#E2E8F0',
        'border-strong': '#CBD5E1',
        input: '#E2E8F0',
        ring: '#4F46E5',
        background: '#F7F9FC',
        surface: '#FFFFFF',
        foreground: '#0F172A',
        'text-secondary': '#475569',
        'text-muted': '#64748B',
        primary: {
          DEFAULT: '#4F46E5',
          hover: '#3730A3',
          dark: '#3730A3',
          subtle: '#EEF2FF',
          foreground: '#FFFFFF',
        },
        secondary: {
          DEFAULT: '#F1F5F9',
          foreground: '#0F172A',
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
          foreground: '#0F172A',
        },
        critical: '#E11D48',
        high: '#EA580C',
        warning: '#D97706',
        success: '#059669',
        info: '#2563EB',
      },
      borderRadius: {
        xl: '16px',
        lg: '12px',
        md: '9px',
        sm: '6px',
      },
      boxShadow: {
        card: '0 1px 2px rgba(15, 23, 42, 0.04), 0 4px 12px rgba(15, 23, 42, 0.03)',
        paper: '0 1px 3px rgba(15, 23, 42, 0.05), 0 10px 30px rgba(15, 23, 42, 0.05)',
        primary: '0 1px 2px rgba(55, 48, 163, 0.25), 0 6px 16px -4px rgba(79, 70, 229, 0.4)',
      },
    },
  },
  plugins: [],
};
