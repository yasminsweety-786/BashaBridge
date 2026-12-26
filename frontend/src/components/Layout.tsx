import React, { useState } from 'react';
import {
  BarChart3,
  History,
  LayoutDashboard,
  Menu,
  Mic,
  Settings,
  ShoppingBag,
  X,
} from 'lucide-react';

export type NavSection = 'dashboard' | 'assistant' | 'ordering' | 'history' | 'analytics' | 'settings';

interface LayoutProps {
  active: NavSection;
  onNavigate: (section: NavSection) => void;
  backendHealthy: boolean | null;
  sttAvailable: boolean | null;
  children: React.ReactNode;
}

const NAV_ITEMS: { id: NavSection; label: string; icon: React.ComponentType<{ className?: string }> }[] = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'assistant', label: 'Voice Assistant', icon: Mic },
  { id: 'ordering', label: 'Universal Actions', icon: ShoppingBag },
  { id: 'history', label: 'Request History', icon: History },
  { id: 'analytics', label: 'Analytics', icon: BarChart3 },
  { id: 'settings', label: 'Settings', icon: Settings },
];

export const Layout: React.FC<LayoutProps> = ({
  active,
  onNavigate,
  backendHealthy,
  sttAvailable,
  children,
}) => {
  const [mobileOpen, setMobileOpen] = useState(false);

  const renderNav = () => (
    <nav className="space-y-1 px-3 py-4" aria-label="Main navigation">
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const isActive = active === item.id;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => {
              onNavigate(item.id);
              setMobileOpen(false);
            }}
            aria-current={isActive ? 'page' : undefined}
            className={`w-full flex items-center gap-2.5 px-3 py-2 text-sm font-medium rounded-md transition-colors ${
              isActive
                ? 'bg-indigo-50 text-indigo-800 border border-indigo-200'
                : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900 border border-transparent'
            }`}
          >
            <Icon className="w-4 h-4 shrink-0" />
            <span>{item.label}</span>
          </button>
        );
      })}
    </nav>
  );

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-slate-50">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:flex-col lg:w-64 lg:shrink-0 bg-white border-r border-slate-200">
        <div className="px-5 py-4 border-b border-slate-200">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-md bg-indigo-700 text-white flex items-center justify-center font-bold text-sm">
              BB
            </div>
            <div>
              <h1 className="text-sm font-bold text-slate-900 leading-tight">BhashaBridge AI</h1>
              <p className="text-[11px] text-slate-500">Telugu-English Speech-to-Intent</p>
            </div>
          </div>
        </div>

        <div className="flex-1">{renderNav()}</div>

        <div className="p-4 border-t border-slate-200 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-slate-500">Backend API</span>
            <span className="inline-flex items-center gap-1.5 font-medium">
              <span
                className={`w-2 h-2 rounded-full ${
                  backendHealthy === true
                    ? 'bg-emerald-500'
                    : backendHealthy === false
                      ? 'bg-rose-500'
                      : 'bg-slate-300'
                }`}
              />
              {backendHealthy === true ? 'Connected' : backendHealthy === false ? 'Offline' : 'Checking'}
            </span>
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-500">Speech Model</span>
            <span className="inline-flex items-center gap-1.5 font-medium">
              <span
                className={`w-2 h-2 rounded-full ${
                  sttAvailable === true
                    ? 'bg-emerald-500'
                    : sttAvailable === false
                      ? 'bg-amber-500'
                      : 'bg-slate-300'
                }`}
              />
              {sttAvailable === true ? 'Ready' : sttAvailable === false ? 'Not loaded' : 'Checking'}
            </span>
          </div>
        </div>
      </aside>

      {/* Mobile Header */}
      <header className="lg:hidden flex items-center justify-between px-4 py-3 bg-white border-b border-slate-200 sticky top-0 z-20">
        <div className="flex items-center gap-2">
          <div className="w-7 h-7 rounded-md bg-indigo-700 text-white flex items-center justify-center font-bold text-xs">
            BB
          </div>
          <span className="text-sm font-bold text-slate-900">BhashaBridge AI</span>
        </div>
        <button
          type="button"
          onClick={() => setMobileOpen((v) => !v)}
          aria-label="Toggle navigation menu"
          className="p-2 rounded-md text-slate-600 hover:bg-slate-100"
        >
          {mobileOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
        </button>
      </header>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="lg:hidden bg-white border-b border-slate-200 shadow-sm z-10">
          {renderNav()}
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1 min-w-0">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-6">{children}</div>
      </main>
    </div>
  );
};
