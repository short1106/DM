/** People who asked their device for less motion get none of it. */
export const lessMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

const page = document.documentElement;
/** Long enough for the logo to come together, see `index.html`. */
const INTRO_MS = 1150;
const REVEAL_MS = 650;

/** Opens the page as a growing circle, like a record coming towards you. */
export function reveal(): void {
  if (lessMotion()) return;
  page.classList.add('revealing');
  setTimeout(() => page.classList.remove('revealing'), REVEAL_MS);
}

/** Ends the start animation as soon as it has played and the app is there. A tap skips the rest. */
export function finishIntro(): void {
  const intro = document.getElementById('intro');
  if (!intro) return;
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    reveal();
    page.classList.remove('starting');
    setTimeout(() => intro.remove(), REVEAL_MS);
  };
  intro.addEventListener('pointerdown', finish);
  setTimeout(finish, Math.max(0, INTRO_MS - performance.now()));
}
