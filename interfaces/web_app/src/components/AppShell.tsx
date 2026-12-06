import { AnimatePresence, motion } from "framer-motion";
import {
  Bell,
  Boxes,
  CheckCircle2,
  ClipboardCheck,
  Database,
  Eye,
  FlaskConical,
  GitBranch,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  ScrollText,
  Settings,
  ShieldAlert,
  Upload,
  User as UserIcon,
  Users,
  X,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useAuth } from "@/auth/AuthProvider";
import { formatRelative, initials, ROLE_LABELS } from "@/lib/format";
import { isDemoMode } from "@/lib/demoAdapter";
import { useDashboard } from "@/lib/queries";
import { useUiStore } from "@/stores/uiStore";
import { Wordmark } from "./Brand";

type NavItem = {
  to: string;
  label: string;
  icon: ReactNode;
  perm?: string;
  badge?: number;
  match?: (pathname: string) => boolean;
};

export function AppShell() {
  const { me, can, signOut } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const dash = useDashboard();
  const { sidebarCollapsed, toggleSidebar, mobileNavOpen, setMobileNavOpen, notifications, markAllRead, clearNotifications } = useUiStore();
  const [notifOpen, setNotifOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const notifRef = useRef<HTMLDivElement>(null);
  const profileRef = useRef<HTMLDivElement>(null);

  const awaiting = dash.data?.counts.awaiting_review ?? 0;
  const runningJobs = dash.data?.counts.jobs_running ?? 0;
  const unreadCount = notifications.filter((n) => !n.read).length + (awaiting > 0 ? 1 : 0);

  // Close mobile nav & popovers on navigation or outside click.
  useEffect(() => {
    setMobileNavOpen(false);
    setNotifOpen(false);
    setProfileOpen(false);
  }, [location.pathname, setMobileNavOpen]);

  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) setNotifOpen(false);
      if (profileRef.current && !profileRef.current.contains(e.target as Node)) setProfileOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, []);

  const iconSize = 17;
  const navItems: NavItem[] = [
    { to: "/", label: "Dashboard", icon: <LayoutDashboard size={iconSize} />, match: (p) => p === "/" },
    {
      to: "/workspace",
      label: "OCT Workspace",
      icon: <Eye size={iconSize} />,
      perm: "image:read",
      match: (p) => p.startsWith("/workspace") || p.startsWith("/images") || p.startsWith("/upload"),
    },
    { to: "/datasets", label: "Dataset Management", icon: <Database size={iconSize} />, perm: "dataset:read" },
    { to: "/models", label: "Model Management", icon: <Boxes size={iconSize} />, perm: "model:read" },
    {
      to: "/training",
      label: "Training & Experiments",
      icon: <FlaskConical size={iconSize} />,
      perm: "job:read",
      badge: runningJobs || undefined,
      match: (p) => p.startsWith("/training") || p.startsWith("/experiments"),
    },
    {
      to: "/reviews",
      label: "Annotations",
      icon: <ClipboardCheck size={iconSize} />,
      perm: "image:read",
      badge: awaiting || undefined,
      match: (p) => p.startsWith("/reviews") || p.startsWith("/annotations"),
    },
    {
      to: "/learning-queue",
      label: "Learning Pipeline",
      icon: <GitBranch size={iconSize} />,
      perm: "learning:read",
      match: (p) => p.startsWith("/learning-queue") || p.startsWith("/pipeline"),
    },
    { to: "/audit", label: "Audit Logs", icon: <ScrollText size={iconSize} />, perm: "audit:read" },
    { to: "/users", label: "User Management", icon: <Users size={iconSize} />, perm: "user:manage" },
    {
      to: "/settings",
      label: "Settings",
      icon: <Settings size={iconSize} />,
      match: (p) => p.startsWith("/settings") || p.startsWith("/operations"),
    },
  ];

  const visibleItems = navItems.filter((item) => !item.perm || can(item.perm));

  const renderNavLinks = (collapsed: boolean) => (
    <nav aria-label="Main navigation" className="flex flex-1 flex-col gap-1 overflow-y-auto px-3 py-4">
      {visibleItems.map((item) => {
        const isCurrent = item.match ? item.match(location.pathname) : location.pathname === item.to || location.pathname.startsWith(`${item.to}/`);
        return (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.to === "/"}
            title={collapsed ? item.label : undefined}
            className={() =>
              `group relative flex h-10 items-center gap-3 rounded-xl px-3 text-[13.5px] font-medium transition-all duration-150 ${
                collapsed ? "justify-center px-0" : ""
              } ${
                isCurrent
                  ? "bg-gradient-to-r from-[#7028E8] to-[#8B5CF6] text-white shadow-[0_4px_14px_rgba(112,40,232,0.45)]"
                  : "text-[#A7A8CA] hover:bg-white/[0.06] hover:text-white"
              }`
            }
          >
            <span className={`shrink-0 ${isCurrent ? "text-white" : "text-[#8B8DB8] group-hover:text-white"}`}>{item.icon}</span>
            {!collapsed && <span className="min-w-0 flex-1 truncate">{item.label}</span>}
            {!collapsed && !!item.badge && (
              <span
                className={`tabular rounded-full px-1.5 py-0.5 text-[11px] font-semibold ${
                  isCurrent ? "bg-white/20 text-white" : "bg-[#7028E8]/30 text-[#D7C4FF]"
                }`}
              >
                {item.badge}
              </span>
            )}
          </NavLink>
        );
      })}
    </nav>
  );

  const userInitials = initials(me?.user.display_name ?? me?.user.username);
  const roleSummary = me?.user.roles.map((r) => ROLE_LABELS[r] ?? r).join(" · ");

  return (
    <div className="flex min-h-screen flex-col bg-porcelain text-ink">
      <a
        href="#main"
        className="sr-only z-50 rounded-lg bg-surface px-3 py-2 text-sm font-medium text-ink shadow-pop focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>

      {/* Top Enterprise Header Bar */}
      <header className="dicnn-topbar-bg sticky top-0 z-40 flex h-14 shrink-0 items-center justify-between border-b border-white/10 px-4 text-white">
        {/* Decorative subtle retinal horizon glow matching reference header */}
        <svg
          aria-hidden="true"
          viewBox="0 0 1200 56"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full opacity-35"
        >
          <defs>
            <linearGradient id="hdrWave" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#7028E8" stopOpacity="0" />
              <stop offset="38%" stopColor="#8B5CF6" stopOpacity="0.8" />
              <stop offset="68%" stopColor="#38BDF8" stopOpacity="0.45" />
              <stop offset="100%" stopColor="#7028E8" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d="M240 44 C420 14, 620 48, 860 18 C980 4, 1080 26, 1200 22" fill="none" stroke="url(#hdrWave)" strokeWidth="2" />
          <path d="M260 50 C460 22, 660 52, 890 26 C1010 14, 1100 32, 1200 30" fill="none" stroke="url(#hdrWave)" strokeWidth="1.2" opacity="0.6" />
        </svg>

        <div className="relative z-10 flex items-center gap-3">
          <button
            type="button"
            aria-label="Open navigation menu"
            onClick={() => setMobileNavOpen(true)}
            className="inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg text-white/80 hover:bg-white/10 hover:text-white lg:hidden"
          >
            <Menu size={19} />
          </button>
          <Link to="/" className="flex items-center">
            <Wordmark />
          </Link>
          <button
            type="button"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={toggleSidebar}
            className="ml-2 hidden h-8 w-8 cursor-pointer items-center justify-center rounded-lg text-[#9D9EC4] transition-colors hover:bg-white/10 hover:text-white lg:inline-flex"
          >
            {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
          </button>
        </div>

        <div className="relative z-10 flex items-center gap-2">
          {can("image:upload") && (
            <Link
              to="/upload"
              className="hidden h-8 items-center gap-1.5 rounded-lg border border-white/15 bg-white/[0.08] px-3 text-xs font-medium text-white transition-colors hover:bg-white/[0.16] sm:inline-flex"
            >
              <Upload size={14} />
              Upload OCT
            </Link>
          )}

          {/* Notification Center */}
          <div className="relative" ref={notifRef}>
            <button
              type="button"
              aria-label="Notifications"
              aria-expanded={notifOpen}
              onClick={() => {
                setNotifOpen((o) => !o);
                setProfileOpen(false);
                markAllRead();
              }}
              className="relative inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-lg text-[#C7C8E6] transition-colors hover:bg-white/10 hover:text-white"
            >
              <Bell size={18} />
              {unreadCount > 0 && (
                <span className="absolute top-1.5 right-1.5 flex h-2 w-2 rounded-full bg-[#A78BFA] ring-2 ring-[#191A42]" />
              )}
            </button>
            <AnimatePresence>
              {notifOpen && (
                <motion.div
                  initial={{ opacity: 0, y: 6, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 4, scale: 0.98 }}
                  transition={{ duration: 0.14 }}
                  className="absolute right-0 mt-2 w-80 overflow-hidden rounded-2xl border border-line bg-surface text-ink shadow-pop"
                >
                  <div className="flex items-center justify-between border-b border-line px-4 py-3">
                    <span className="text-sm font-semibold">Notifications</span>
                    {notifications.length > 0 && (
                      <button type="button" onClick={clearNotifications} className="cursor-pointer text-xs font-medium text-violet hover:underline">
                        Clear all
                      </button>
                    )}
                  </div>
                  <div className="max-h-80 divide-y divide-line overflow-y-auto">
                    {awaiting > 0 && (
                      <Link
                        to="/reviews"
                        className="flex items-start gap-3 px-4 py-3 text-xs transition-colors hover:bg-porcelain"
                      >
                        <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-wash text-amber">
                          <ClipboardCheck size={14} />
                        </span>
                        <div>
                          <p className="font-semibold text-ink">
                            {awaiting} annotation{awaiting === 1 ? "" : "s"} awaiting review
                          </p>
                          <p className="mt-0.5 text-muted">Open the review queue to inspect expert corrections.</p>
                        </div>
                      </Link>
                    )}
                    {notifications.map((n) => (
                      <div key={n.id} className="flex items-start gap-3 px-4 py-3 text-xs">
                        <span
                          className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg ${
                            n.tone === "danger" ? "bg-danger-wash text-danger" : "bg-ok-wash text-ok"
                          }`}
                        >
                          <CheckCircle2 size={13} />
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="text-ink">{n.message}</p>
                          <p className="mt-0.5 text-[11px] text-faint">{formatRelative(n.at)}</p>
                        </div>
                      </div>
                    ))}
                    {awaiting === 0 && notifications.length === 0 && (
                      <p className="px-4 py-6 text-center text-xs text-muted">No new notifications.</p>
                    )}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          {/* User Profile Menu */}
          <div className="relative" ref={profileRef}>
            <button
              type="button"
              aria-label="User profile menu"
              aria-expanded={profileOpen}
              onClick={() => {
                setProfileOpen((o) => !o);
                setNotifOpen(false);
              }}
              className="flex cursor-pointer items-center gap-2.5 rounded-full border border-white/15 bg-white/[0.06] py-1 pr-3 pl-1 transition-colors hover:bg-white/[0.14]"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-gradient-to-br from-[#8B5CF6] to-[#7028E8] text-xs font-bold text-white shadow-sm">
                {userInitials}
              </span>
              <span className="hidden text-left leading-tight md:block">
                <span className="block max-w-32 truncate text-xs font-semibold text-white">{me?.user.display_name}</span>
                <span className="block max-w-32 truncate text-[10px] text-[#A9AAD0]">{roleSummary}</span>
              </span>
            </button>
            <AnimatePresence>
              {profileOpen && (
                <motion.div
                  initial={{ opacity: 0, y: 6, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: 4, scale: 0.98 }}
                  transition={{ duration: 0.14 }}
                  className="absolute right-0 mt-2 w-60 overflow-hidden rounded-2xl border border-line bg-surface text-ink shadow-pop"
                >
                  <div className="border-b border-line px-4 py-3">
                    <p className="truncate text-sm font-semibold text-ink">{me?.user.display_name}</p>
                    <p className="truncate text-xs text-muted">{me?.user.email ?? me?.user.username}</p>
                    <p className="mt-1 inline-block rounded-full bg-lavender px-2 py-0.5 text-[11px] font-medium text-violet">{roleSummary}</p>
                  </div>
                  <div className="p-1.5">
                    <Link
                      to="/settings"
                      className="flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-ink-2 transition-colors hover:bg-porcelain hover:text-ink"
                    >
                      <UserIcon size={15} className="text-muted" />
                      Account & Settings
                    </Link>
                    <button
                      type="button"
                      onClick={async () => {
                        await signOut();
                        navigate("/login", { replace: true, state: { signedOut: true } });
                      }}
                      className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-danger transition-colors hover:bg-danger-wash"
                    >
                      <LogOut size={15} />
                      Sign out
                    </button>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </header>

      <div className="flex min-h-[calc(100vh-56px)] flex-1">
        {/* Desktop Persistent Dark Navy Sidebar */}
        <aside
          className={`dicnn-nav-bg sticky top-14 hidden h-[calc(100vh-56px)] shrink-0 flex-col border-r border-white/10 transition-[width] duration-200 lg:flex ${
            sidebarCollapsed ? "w-[74px]" : "w-60"
          }`}
        >
          {renderNavLinks(sidebarCollapsed)}
          <div className="border-t border-white/10 p-3">
            <button
              type="button"
              onClick={async () => {
                await signOut();
                navigate("/login", { replace: true, state: { signedOut: true } });
              }}
              title="Sign out"
              className={`flex h-9 w-full cursor-pointer items-center gap-3 rounded-xl px-3 text-[13px] font-medium text-[#A7A8CA] transition-colors hover:bg-white/[0.06] hover:text-white ${
                sidebarCollapsed ? "justify-center px-0" : ""
              }`}
            >
              <LogOut size={16} className="shrink-0" />
              {!sidebarCollapsed && <span>Sign out</span>}
            </button>
          </div>
        </aside>

        {/* Mobile Drawer Sidebar */}
        <AnimatePresence>
          {mobileNavOpen && (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              className="fixed inset-0 z-50 bg-navy/60 backdrop-blur-[2px] lg:hidden"
              onClick={() => setMobileNavOpen(false)}
            >
              <motion.aside
                initial={{ x: -260 }}
                animate={{ x: 0 }}
                exit={{ x: -260 }}
                transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
                onClick={(e) => e.stopPropagation()}
                className="dicnn-nav-bg flex h-full w-64 flex-col shadow-pop"
              >
                <div className="flex h-14 items-center justify-between border-b border-white/10 px-4">
                  <Wordmark />
                  <button
                    type="button"
                    aria-label="Close navigation menu"
                    onClick={() => setMobileNavOpen(false)}
                    className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg text-white/75 hover:bg-white/10 hover:text-white"
                  >
                    <X size={18} />
                  </button>
                </div>
                {renderNavLinks(false)}
              </motion.aside>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Main Workspace Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <ResearchStrip />
          <main id="main" className="min-w-0 flex-1">
            <motion.div
              key={location.pathname.split("/").slice(0, 2).join("/")}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.16 }}
              className="h-full"
            >
              <Outlet />
            </motion.div>
          </main>
        </div>
      </div>
    </div>
  );
}

/** Persistent, non-dismissible statement of intended use. */
function ResearchStrip() {
  const demo = isDemoMode();
  return (
    <div className={`flex flex-wrap items-center gap-2 border-b px-5 py-1.5 text-[11.5px] ${demo ? "border-amber/30 bg-amber-wash/80 text-ink" : "border-line bg-lavender/60 text-ink-2"}`}>
      <ShieldAlert size={13} className={`shrink-0 ${demo ? "text-amber" : "text-violet"}`} aria-hidden="true" />
      {demo && (
        <span className="rounded-full bg-amber px-2 py-0.5 text-[10px] font-bold tracking-wide text-white uppercase">
          Demo Preview Mode
        </span>
      )}
      <span className="truncate sm:whitespace-normal">
        {demo ? (
          <>
            <strong className="font-semibold text-ink">Illustrative sample data only</strong> — synthetic OCT B-scans and preview metrics for UI walkthrough, not clinical performance.
          </>
        ) : (
          <>
            <strong className="font-semibold text-ink">Research use only.</strong> Not for diagnosis or treatment decisions. No regulatory clearance.
            Model uncertainty represents prediction variance, not clinical certainty.
          </>
        )}
      </span>
    </div>
  );
}

export function Page({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return <div className={`mx-auto w-full px-4 py-6 sm:px-6 lg:px-8 ${wide ? "max-w-[1520px]" : "max-w-[1240px]"}`}>{children}</div>;
}
