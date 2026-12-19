import { Settings } from 'lucide-react';
import { NavLink } from 'react-router-dom';
import { LogoLockup } from '@/components/ui';
import { useCurrentUser } from '@/hooks/queries';
import { cn } from '@/lib/cn';
import { isLead } from '@/lib/permissions';
import { FLOW_NAV, visibleFor } from './nav';
import { NotificationBell } from './NotificationBell';
import { TaskSearch } from './TaskSearch';
import { UserSwitcher } from './UserSwitcher';

function Logo() {
  return (
    <NavLink to="/" className="flex shrink-0 items-center gap-2.5" aria-label="Taskline 首頁">
      <LogoLockup />
    </NavLink>
  );
}

export function TopBar() {
  const { data: me } = useCurrentUser();
  const lead = isLead(me);
  return (
    <header className="flex shrink-0 flex-wrap items-center gap-3 lg:flex-nowrap">
      <Logo />
      <nav aria-label="流程" className="order-3 hidden w-full gap-2 overflow-x-auto lg:order-none lg:ml-4 lg:flex lg:w-auto">
        {visibleFor(FLOW_NAV, lead).map(({ to, label, leaderLabel, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              cn(
                'inline-flex h-10 shrink-0 items-center gap-2 rounded-full border pl-1.5 pr-4 text-sm font-medium transition-colors duration-150',
                isActive
                  ? 'border-neutral-900 bg-neutral-900 text-white'
                  : 'border-gray-200 bg-white text-gray-600 hover:bg-gray-50 hover:text-gray-900',
              )
            }
          >
            {({ isActive }) => (
              <>
                <span
                  className={cn(
                    'flex h-7 w-7 items-center justify-center rounded-full',
                    isActive ? 'bg-white text-gray-900' : 'bg-gray-100 text-gray-600',
                  )}
                >
                  <Icon className="h-4 w-4" strokeWidth={1.75} />
                </span>
                {(lead && leaderLabel) || label}
              </>
            )}
          </NavLink>
        ))}
      </nav>
      <div className="ml-auto flex min-w-0 items-center gap-2">
        <div className="hidden sm:block">
          <TaskSearch />
        </div>
        <NotificationBell />
        <NavLink
          to="/settings"
          aria-label="個人設定"
          className={({ isActive }) =>
            cn(
              'flex h-10 w-10 shrink-0 items-center justify-center rounded-full border transition-colors duration-150',
              isActive ? 'border-neutral-900 bg-neutral-900 text-white' : 'border-gray-200 bg-white text-gray-600 hover:bg-gray-50',
            )
          }
        >
          <Settings className="h-4 w-4" strokeWidth={1.75} />
        </NavLink>

        <UserSwitcher />
      </div>
      <div className="order-4 w-full sm:hidden">
        <TaskSearch />
      </div>
    </header>
  );
}
