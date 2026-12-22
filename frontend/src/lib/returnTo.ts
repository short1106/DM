const KEY = 'dulidan.return-to';

/** Links to a jam survive the detour over login and invite. */
export function rememberPath(path: string): void {
  if (path.startsWith('/jam/')) sessionStorage.setItem(KEY, path);
}

/** Reading twice is fine, React renders pages twice in development. */
export const rememberedPath = (): string => sessionStorage.getItem(KEY) ?? '/suche';

export const forgetPath = (): void => sessionStorage.removeItem(KEY);
