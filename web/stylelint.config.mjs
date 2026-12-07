// stylelint, strict (phase 1.8, checked against
// stylelint 17.16 and stylelint-declaration-strict-value 1.12). The edit hook
// and `npm run lint:css` use this once .claude/hooks/STRICT exists.
export default {
  plugins: ['stylelint-declaration-strict-value'],
  rules: {
    // No transition: all.
    'declaration-property-value-disallowed-list': {
      transition: ['/\\ball\\b/'],
      'transition-property': ['all'],
    },
    // Colors only from tokens.
    'color-no-hex': true,
    'color-named': 'never',
    'function-disallowed-list': ['rgb', 'rgba', 'hsl', 'hsla', 'oklch', 'oklab', 'lab', 'lch', 'color'],
    // Values that must come from var(--…): color, type size, stacking,
    // corners and motion. Functions (color-mix, calc, max) are allowed by the
    // plugin's default, so a value built from tokens passes.
    'scale-unlimited/declaration-strict-value': [
      ['/color$/', 'background-color', 'fill', 'stroke', 'font-size', 'z-index', 'border-radius',
        'transition-duration', 'animation-duration', 'transition-timing-function'],
      { ignoreValues: ['currentColor', 'transparent', 'inherit', 'initial', 'unset', 'none', '0'] },
    ],
    // @media width conditions only through custom media (--medium, --expanded, --large, --xl).
    'media-feature-name-disallowed-list': ['width', 'min-width', 'max-width'],
    'declaration-no-important': true,
  },
  overrides: [
    {
      // Token, palette and custom-media definition files may hold raw values,
      // and tokens.css's reduced-motion rule must beat every animation in the
      // app, as its select floor must beat every section's padding under a
      // finger, which is what !important is for.
      files: ['**/tokens*.css', '**/palette*.css', '**/media.css'],
      rules: {
        'color-no-hex': null,
        'color-named': null,
        'function-disallowed-list': null,
        'scale-unlimited/declaration-strict-value': null,
        'media-feature-name-disallowed-list': null,
        'declaration-no-important': null,
      },
    },
  ],
};
