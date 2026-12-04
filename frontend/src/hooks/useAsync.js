import { useCallback, useEffect, useRef, useState } from 'react';

/** Run an async loader on mount / when deps change. Returns { data, error, loading, reload, setData }. */
export function useAsync(loader, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const seq = useRef(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(loader, deps);

  const run = useCallback(() => {
    const id = ++seq.current;
    setState((s) => ({ ...s, loading: true, error: null }));
    return load()
      .then((data) => {
        if (id === seq.current) setState({ data, error: null, loading: false });
      })
      .catch((error) => {
        if (id === seq.current) setState({ data: null, error, loading: false });
      });
  }, [load]);

  useEffect(() => {
    run();
  }, [run]);

  const setData = useCallback((data) => setState((s) => ({ ...s, data })), []);
  return { ...state, reload: run, setData };
}
