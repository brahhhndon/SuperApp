// Lenient stylelint config used by the edit hook until phase 1.8 creates .claude/hooks/STRICT.
// Only rules that legacy CSS can satisfy immediately. Copy to the repo root as stylelint.lenient.config.mjs.
export default {
  rules: {
    'declaration-property-value-disallowed-list': {
      transition: ['/\\ball\\b/'],
      'transition-property': ['all'],
    },
  },
};
