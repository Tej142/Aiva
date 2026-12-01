import * as baileys from '@whiskeysockets/baileys';

const {
  fetchLatestWaWebVersion,
  fetchLatestBaileysVersion,
  Browsers
} = baileys;

export const DEFAULT_FALLBACK_WA_VERSION = [2, 3000, 1056653580];

const VERSION_CACHE_TTL_MS = 6 * 60 * 60 * 1000;

let cachedVersion = null;
let cachedSource = null;
let cachedAtMs = 0;
let inflightPromise = null;

function isValidWaVersion(version) {
  return (
    Array.isArray(version) &&
    version.length >= 3 &&
    Number.isFinite(version[0]) &&
    Number.isFinite(version[1]) &&
    Number.isFinite(version[2]) &&
    version[0] >= 2 &&
    version[1] >= 3000
  );
}

export function invalidateWaVersionCache() {
  cachedVersion = null;
  cachedSource = null;
  cachedAtMs = 0;
}

export function getBridgeBrowser() {
  return Browsers.ubuntu('Chrome');
}

export async function resolveWaVersion({ forceRefresh = false } = {}) {
  const now = Date.now();
  if (!forceRefresh && cachedVersion && now - cachedAtMs < VERSION_CACHE_TTL_MS) {
    return { version: cachedVersion, source: cachedSource || 'cache' };
  }
  if (!forceRefresh && inflightPromise) {
    return inflightPromise;
  }

  const run = (async () => {
    if (typeof fetchLatestWaWebVersion === 'function') {
      try {
        const res = await fetchLatestWaWebVersion({});
        if (isValidWaVersion(res?.version)) {
          cachedVersion = res.version;
          cachedSource = 'wa_web';
          cachedAtMs = Date.now();
          return { version: cachedVersion, source: cachedSource };
        }
      } catch (_) {
        // Fall through to Baileys static version or hardcoded fallback
      }
    }

    if (typeof fetchLatestBaileysVersion === 'function') {
      try {
        const res = await fetchLatestBaileysVersion();
        if (isValidWaVersion(res?.version)) {
          cachedVersion = res.version;
          cachedSource = 'baileys';
          cachedAtMs = Date.now();
          return { version: cachedVersion, source: cachedSource };
        }
      } catch (_) {
        // Fall through to hardcoded fallback
      }
    }

    cachedVersion = [...DEFAULT_FALLBACK_WA_VERSION];
    cachedSource = 'fallback';
    cachedAtMs = Date.now();
    return { version: cachedVersion, source: cachedSource };
  })();

  inflightPromise = run;
  try {
    return await run;
  } finally {
    if (inflightPromise === run) {
      inflightPromise = null;
    }
  }
}
