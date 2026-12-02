import { useEffect } from "react";

/**
 * Runs a data-loading function when it changes (e.g. when its dependencies change).
 * The call is deferred to a timer so state updates inside `load` are not made
 * synchronously in the effect body (react-hooks/set-state-in-effect).
 */
export function useLoadEffect(load: () => void | Promise<unknown>) {
  useEffect(() => {
    const timer = setTimeout(() => {
      void load();
    }, 0);
    return () => clearTimeout(timer);
  }, [load]);
}
