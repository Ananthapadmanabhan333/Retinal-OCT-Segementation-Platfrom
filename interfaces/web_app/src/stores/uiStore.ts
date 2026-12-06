import { create } from "zustand";

export type NotificationItem = {
  id: string;
  message: string;
  tone: "success" | "danger" | "info";
  at: string;
  read: boolean;
};

type UiState = {
  sidebarCollapsed: boolean;
  mobileNavOpen: boolean;
  notifications: NotificationItem[];
  toggleSidebar: () => void;
  setMobileNavOpen: (open: boolean) => void;
  pushNotification: (item: { message: string; tone?: NotificationItem["tone"] }) => void;
  markAllRead: () => void;
  clearNotifications: () => void;
};

export const useUiStore = create<UiState>((set) => ({
  sidebarCollapsed: false,
  mobileNavOpen: false,
  notifications: [],
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setMobileNavOpen: (open) => set({ mobileNavOpen: open }),
  pushNotification: ({ message, tone = "info" }) =>
    set((s) => ({
      notifications: [
        { id: `${Date.now()}-${Math.random()}`, message, tone, at: new Date().toISOString(), read: false },
        ...s.notifications,
      ].slice(0, 25),
    })),
  markAllRead: () =>
    set((s) => ({
      notifications: s.notifications.map((n) => ({ ...n, read: true })),
    })),
  clearNotifications: () => set({ notifications: [] }),
}));
