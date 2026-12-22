/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', "ui-sans-serif", "system-ui", "-apple-system", "sans-serif"],
        mono: ['"Inter"', '"Plus Jakarta Sans"', "ui-sans-serif", "system-ui", "sans-serif"],
        code: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        /* OS Claims Signature Marine Teal & Deep Navy Scale */
        brand: {
          50:  "#EEF6FA",
          100: "#D7ECF4",
          200: "#B8DAE8",
          300: "#85C0D8",
          400: "#3E9BBF",
          500: "#14759B",
          600: "#0E5A7A",
          700: "#0B4A66",
          800: "#123C59",
          900: "#17365D",
        },
        teal: {
          50:  "#EEF6FA",
          100: "#D7ECF4",
          200: "#B8DAE8",
          300: "#85C0D8",
          400: "#3E9BBF",
          500: "#14759B",
          600: "#0E5A7A",
          700: "#0B4A66",
          800: "#123C59",
          900: "#17365D",
        },
        sidebar: {
          bg:      "#17365D",
          surface: "#123C59",
          hover:   "#1B4A70",
          active:  "#0E5A7A",
          border:  "#234B7A",
          text:    "#DBEAFE",
          muted:   "#93C5FD",
          heading: "#EFF6FF",
        },
      },
      boxShadow: {
        card: "none",
        "card-hover": "none",
      },
    },
  },
  plugins: [],
};
