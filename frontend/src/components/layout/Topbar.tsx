import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../../context/AuthContext";
import { BookIcon, UserIcon } from "../icons/AppIcons";

interface TopbarProps {
  role?: string;
  homeTo?: string;
}

export function Topbar({ homeTo = "/" }: TopbarProps) {
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [logoutError, setLogoutError] = useState(false);
  const [busy, setBusy] = useState(false);
  const { user, logout } = useAuth();
  const location = useLocation();
  const switcherRef = useRef<HTMLDivElement>(null);
  const currentSection = location.pathname.startsWith("/admin") ? "admin" : "reader";
  const appSections = user?.role === "curator"
    ? [{ key: "reader", label: "Учёный", to: "/" }, { key: "admin", label: "Администратор", to: "/admin" }]
    : [{ key: "reader", label: "Учёный", to: "/" }];

  useEffect(() => {
    if (!isMenuOpen) return;
    function handleDocumentClick(event: MouseEvent) {
      if (!switcherRef.current?.contains(event.target as Node)) setIsMenuOpen(false);
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === "Escape") setIsMenuOpen(false);
    }
    document.addEventListener("mousedown", handleDocumentClick);
    document.addEventListener("keydown", handleEscape);
    return () => {
      document.removeEventListener("mousedown", handleDocumentClick);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [isMenuOpen]);

  async function handleLogout() {
    setBusy(true);
    setLogoutError(false);
    try { await logout(); } catch { setLogoutError(true); } finally { setBusy(false); }
  }

  return (
    <header className="topbar">
      <div className="topbar__container container container_center">
        <Link className="brand" to={homeTo}>
          <span className="brand__logo"><BookIcon /></span>
          <span className="brand__title">Цифровой учёный</span>
        </Link>
        <div className="profile-switcher" ref={switcherRef}>
          <button className={`profile-button${isMenuOpen ? " profile-button_open" : ""}`} type="button"
            aria-haspopup="menu" aria-expanded={isMenuOpen} onClick={() => setIsMenuOpen(!isMenuOpen)}>
            <span className="profile-button__icon"><UserIcon /></span>
            <span className="profile-button__text">{user?.full_name || user?.username} · {user?.role === "curator" ? "Администратор" : "Учёный"}</span>
            <span className="profile-button__chevron">⌄</span>
          </button>
          {isMenuOpen && <div className="profile-menu" role="menu">
            <Link className="profile-menu__item" to="/profile" role="menuitem" onClick={() => setIsMenuOpen(false)}>Мой профиль</Link>
            {appSections.map((section) => <Link key={section.key}
              className={`profile-menu__item${section.key === currentSection ? " profile-menu__item_active" : ""}`}
              to={section.to} role="menuitem" aria-current={section.key === currentSection ? "page" : undefined}
              onClick={() => setIsMenuOpen(false)}>
              <span className="profile-menu__icon"><UserIcon /></span><span>{section.label}</span>
            </Link>)}
            <button type="button" className="profile-menu__item auth-logout" role="menuitem" disabled={busy} onClick={handleLogout}>
              {busy ? "Выходим…" : "Выйти"}
            </button>
            {logoutError && <p className="auth-card__error" role="alert">Не удалось выйти. Попробуйте ещё раз.</p>}
          </div>}
        </div>
      </div>
    </header>
  );
}
