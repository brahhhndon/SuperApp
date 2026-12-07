import { useState } from 'react';
import './recipe-cover.css';

const PALETTES = [
  { primary: 'var(--k-accent)', secondary: 'var(--k-paper-warning)' },
  { primary: 'var(--k-paper-warning)', secondary: 'var(--k-paper-positive)' },
  { primary: 'var(--k-paper-positive)', secondary: 'var(--k-paper-info)' },
  { primary: 'var(--k-paper-info)', secondary: 'var(--k-accent)' },
  { primary: 'var(--k-paper-critical)', secondary: 'var(--k-paper-warning)' },
  { primary: 'var(--k-positive)', secondary: 'var(--k-paper-info)' },
];

const MOTIFS = ['herbs', 'bowl', 'citrus', 'whisk'];

/** Deterministic FNV-1a 32-bit hash for stable cover selection per recipe. */
function hashSeed(input) {
  let h = 2166136261;
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function safeHttpsUrl(url) {
  if (typeof url !== 'string') return '';
  const trimmed = url.trim().replace(/^http:\/\//i, 'https://');
  if (!/^https:\/\//i.test(trimmed)) return '';
  try {
    const parsed = new URL(trimmed);
    return parsed.protocol === 'https:' ? trimmed : '';
  } catch {
    return '';
  }
}

function MotifArt({ motif, palette }) {
  const { primary, secondary } = palette;
  if (motif === 'herbs') {
    return (
      <g fill="none" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="222" cy="54" r="34" stroke={secondary} strokeOpacity="0.28" strokeWidth="1.25" />
        <path d="M 74 106 Q 150 64 246 24" stroke={primary} strokeWidth="2" />
        <path d="M 118 82 Q 96 58 118 42 Q 134 58 118 82 Z" stroke={primary} strokeWidth="1.75" />
        <path d="M 148 67 Q 172 86 184 62 Q 168 50 148 67 Z" stroke={primary} strokeWidth="1.75" />
        <path d="M 176 53 Q 158 28 184 20 Q 196 38 176 53 Z" stroke={primary} strokeWidth="1.75" />
        <path d="M 206 40 Q 228 56 238 36 Q 222 24 206 40 Z" stroke={secondary} strokeWidth="1.6" />
        <path d="M 118 82 L 118 55 M 148 67 L 171 66 M 176 53 L 181 31" stroke={primary} strokeOpacity="0.55" strokeWidth="1.25" />
      </g>
    );
  }
  if (motif === 'bowl') {
    return (
      <g fill="none" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="160" cy="60" r="44" stroke="var(--k-rule)" strokeWidth="1.25" />
        <path d="M 122 44 A 41 41 0 1 1 134 92" stroke={primary} strokeWidth="2" />
        <path d="M 192 50 A 32 32 0 1 1 142 34" stroke={secondary} strokeWidth="1.75" />
        <circle cx="160" cy="60" r="16" stroke={primary} strokeOpacity="0.65" strokeWidth="1.5" />
        <line x1="214" y1="20" x2="274" y2="96" stroke={secondary} strokeOpacity="0.45" strokeWidth="1.5" />
        <line x1="226" y1="16" x2="284" y2="90" stroke={primary} strokeOpacity="0.45" strokeWidth="1.5" />
      </g>
    );
  }
  if (motif === 'citrus') {
    return (
      <g fill="none" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="160" cy="60" r="42" stroke={primary} strokeWidth="2" />
        <circle cx="160" cy="60" r="35" stroke={primary} strokeOpacity="0.45" strokeWidth="1.25" />
        <circle cx="160" cy="60" r="4" stroke={secondary} strokeWidth="1.5" />
        <line x1="160" y1="25" x2="160" y2="95" stroke={primary} strokeWidth="1.5" />
        <line x1="129.7" y1="42.5" x2="190.3" y2="77.5" stroke={primary} strokeWidth="1.5" />
        <line x1="129.7" y1="77.5" x2="190.3" y2="42.5" stroke={primary} strokeWidth="1.5" />
        <path d="M 226 86 A 20 20 0 0 1 262 68" stroke={secondary} strokeWidth="1.75" />
        <circle cx="246" cy="84" r="14" stroke={secondary} strokeOpacity="0.35" strokeWidth="1.25" />
      </g>
    );
  }
  return (
    <g fill="none" strokeLinecap="round" strokeLinejoin="round">
      <path d="M 16 74 Q 76 30 136 62 T 256 54 T 304 42" stroke={primary} strokeWidth="2" />
      <path d="M 16 88 Q 84 48 152 78 T 288 64" stroke={secondary} strokeWidth="1.75" />
      <path d="M 24 54 Q 94 18 164 46 T 296 34" stroke={primary} strokeOpacity="0.42" strokeWidth="1.25" />
      <ellipse cx="222" cy="60" rx="28" ry="14" transform="rotate(-18 222 60)" stroke={primary} strokeOpacity="0.65" strokeWidth="1.5" />
      <ellipse cx="222" cy="60" rx="18" ry="8" transform="rotate(-18 222 60)" stroke={secondary} strokeOpacity="0.55" strokeWidth="1.25" />
    </g>
  );
}

export default function RecipeCover({ recipe: r, variant = 'card', onPhotoError }) {
  const seed = `${r?.cat || ''}|${r?.cuisine || ''}|${r?.title || ''}`;
  const hash = hashSeed(seed);
  const paletteIdx = hash % PALETTES.length;
  const motif = MOTIFS[(hash >>> 3) % MOTIFS.length];
  const palette = PALETTES[paletteIdx];

  const validUrl = safeHttpsUrl(r?.imageUrl);
  const [loadedUrl, setLoadedUrl] = useState('');
  const [failedUrl, setFailedUrl] = useState('');
  const loaded = Boolean(validUrl && loadedUrl === validUrl);
  const failed = Boolean(validUrl && failedUrl === validUrl);

  return (
    <div className={`recipe-cover recipe-cover--${variant} recipe-cover-tone-${paletteIdx}`}>
      <svg
        aria-hidden="true"
        className="recipe-cover-svg"
        viewBox="0 0 320 120"
        preserveAspectRatio="xMidYMid slice"
      >
        <rect x="0" y="0" width="320" height="120" fill="none" />
        <line x1="0" y1="60" x2="320" y2="60" stroke="var(--k-rule)" strokeOpacity="0.35" strokeWidth="1" />
        <line x1="160" y1="0" x2="160" y2="120" stroke="var(--k-rule)" strokeOpacity="0.25" strokeWidth="1" />
        <MotifArt motif={motif} palette={palette} />
      </svg>
      {validUrl && !failed && (
        <img
          src={validUrl}
          alt=""
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          className={loaded ? 'recipe-cover-img is-loaded' : 'recipe-cover-img'}
          onLoad={() => setLoadedUrl(validUrl)}
          onError={() => {
            setFailedUrl(validUrl);
            onPhotoError?.(r?.imageUrl || validUrl);
          }}
        />
      )}
    </div>
  );
}
