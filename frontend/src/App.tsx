import type { JSX } from "react";
import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider, useAuth } from "./auth/AuthContext";
import { TokenExpiryBadge } from "./components/TokenExpiryBadge";
import { BooksPage } from "./pages/BooksPage";
import { LoginPage } from "./pages/LoginPage";
import { RecommendationsPage } from "./pages/RecommendationsPage";

function RequireAuth({ children }: { children: JSX.Element }) {
  const { isAuthenticated, isBootstrapping } = useAuth();
  if (isBootstrapping) return <div className="page-loading">Loading session…</div>;
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return children;
}

function NavBar() {
  const { isAuthenticated, user, logout } = useAuth();
  if (!isAuthenticated) return null;

  return (
    <nav className="navbar">
      <div className="navbar-links">
        <span className="navbar-brand">Book Review</span>
        <Link to="/books">Books</Link>
        <Link to="/recommendations">Recommendations</Link>
      </div>
      <div className="navbar-right">
        <TokenExpiryBadge />
        <span className="navbar-user">{user?.name}</span>
        <button type="button" className="link-button" onClick={logout}>
          Log out
        </button>
      </div>
    </nav>
  );
}

function AppRoutes() {
  return (
    <>
      <NavBar />
      <main className="app-main">
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/books"
            element={
              <RequireAuth>
                <BooksPage />
              </RequireAuth>
            }
          />
          <Route
            path="/recommendations"
            element={
              <RequireAuth>
                <RecommendationsPage />
              </RequireAuth>
            }
          />
          <Route path="*" element={<Navigate to="/books" replace />} />
        </Routes>
      </main>
    </>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}
