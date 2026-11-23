import { useEffect } from 'react';

type Moments = {
  mountAll(root: Element): Promise<unknown>;
  unmountAll(root: Element): void;
};

/** Start the design kit after React commits the intake, and release its scroll observer on departure. */
export function useIntakeMotion(isIntake: boolean) {
  useEffect(() => {
    const main = document.querySelector('.intake-home');
    if (!isIntake || !main || !document.documentElement.hasAttribute('data-motion')) return;
    let active = true;
    let moments: Moments | undefined;
    const moduleAt = (path: string) => import(/* @vite-ignore */ new URL(path, document.baseURI).href);
    void Promise.all([moduleAt('/assets/motion/motion.js'), moduleAt('/assets/moments/moments.js')])
      .then(async ([motion, module]) => {
        if (!active) return;
        motion.refresh();
        moments = module as Moments;
        await moments.mountAll(main);
        if (!main.isConnected) moments.unmountAll(main);
      })
      .catch(() => document.documentElement.classList.add('m-enter-done'));
    return () => {
      active = false;
      moments?.unmountAll(main);
    };
  }, [isIntake]);
}
