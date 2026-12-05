import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api, setUnauthorizedHandler, tokenStore } from '../services/api';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(Boolean(tokenStore.get()));

  // Local sign-out (expired session) only clears tokens; an explicit sign-out also ends the session server-side.
  const forget = useCallback(() => {
    tokenStore.clear();
    setUser(null);
  }, []);
  const logout = useCallback(() => {
    const refresh = tokenStore.getRefresh();
    if (refresh) api.logout(refresh).catch(() => {});
    forget();
  }, [forget]);

  useEffect(() => {
    setUnauthorizedHandler(forget);
    if (!tokenStore.get()) return;
    api
      .me()
      .then(setUser)
      .catch(() => forget())
      .finally(() => setChecking(false));
  }, [forget]);

  const accept = useCallback((res) => {
    tokenStore.setPair(res);
    setUser(res.user);
    return res.user;
  }, []);

  const value = useMemo(
    () => ({
      user,
      checking,
      login: (email, password) => api.login(email, password).then(accept),
      register: (email, password) => api.register(email, password).then(accept),
      logout,
    }),
    [user, checking, accept, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
