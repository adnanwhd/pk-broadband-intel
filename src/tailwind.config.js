const v = (n) => `var(--${n})`;
module.exports = {
  content: ['./src/app.jsx', './site/index.html'],
  theme: { extend: {
    colors: { bg: v('bg'), ink: v('ink'), soft: v('soft'), line: v('line'), zone: v('zone'), brand: v('brand'), onbrand: v('onbrand'),
              good: v('good'), bad: v('bad'), ftth: v('ftth'), dsl: v('dsl'), cable: v('cable'), fwa: v('fwa') },
    fontFamily: { head: ['"Space Grotesk"', 'system-ui', 'sans-serif'], sans: ['Inter', 'system-ui', 'sans-serif'] },
  } },
};
