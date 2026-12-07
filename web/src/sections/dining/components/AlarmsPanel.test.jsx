/**
 * Her Alarms panel (2026-11-14, "Let her sync to her own calendar, not mine"):
 * no Sync and no remove, since both write his calendar; his panel keeps them.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import AlarmsPanel from './AlarmsPanel.jsx';

const alarm = { id: 3, restaurant_id: 1, restaurant_name: 'Torrisi', drop_at: '2026-12-01T10:00:00',
  drop_label: 'Tue Dec 1 at 10:00am', target_dates: ['2026-12-31'], target_labels: ['Thu Dec 31'],
  effective_speed_tier: 0 };
const status = (over) => ({ enabled: true, authorized: true, can_sync: true, horizon_days: 21, reminder_minutes: 10,
  starred_count: 1, idle: false, message: '1 alarm(s) on your calendar.', alarms: [alarm], pending: [], ...over });

function open() {
  // The panel is a Fold, closed at first.
  screen.getByRole('button', { name: /Drop alarms/ }).click();
}

describe('AlarmsPanel', () => {
  it('offers him Sync and remove', async () => {
    render(<AlarmsPanel status={status()} onSync={() => {}} onDelete={() => {}} />);
    open();
    expect(await screen.findByRole('button', { name: 'Sync alarms' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove the alarm for Torrisi' })).toBeInTheDocument();
  });

  it('offers her neither, and says her calendar is not connected', async () => {
    render(<AlarmsPanel status={status({ can_sync: false, authorized: false, alarms: [], pending: [{ ...alarm, id: 0 }] })}
      onSync={() => {}} onDelete={() => {}} />);
    open();
    expect(await screen.findByText(/Connect your own calendar/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Sync alarms' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Remove the alarm/ })).toBeNull();
  });

  // Her own calendar (2026-11-14): Connect, then Sync and Disconnect, or Reconnect.
  const own = (over) => ({ state: 'not_connected', email: '', can_connect: true,
    connect_url: '/auth/my-calendar/start', message: 'Connect your own Google Calendar.', expires_on: null, ...over });
  const hers = (calendar, over) => status({ can_sync: false, can_remove: false, authorized: false, alarms: [],
    pending: [{ ...alarm, id: 0 }], own_calendar: calendar, ...over });

  it('offers her Connect my Google Calendar as a link to her own consent', async () => {
    render(<AlarmsPanel status={hers(own())} onSync={() => {}} onDelete={() => {}} />);
    open();
    const link = await screen.findByRole('link', { name: 'Connect my Google Calendar' });
    expect(link.getAttribute('href')).toBe('/auth/my-calendar/start');
    expect(screen.queryByRole('button', { name: 'Sync alarms' })).toBeNull();
  });

  it('offers no Connect when the server is not set up for it', async () => {
    render(<AlarmsPanel status={hers(own({ can_connect: false, message: 'Not set up on the server yet.' }))}
      onSync={() => {}} onDelete={() => {}} />);
    open();
    expect(await screen.findByText(/Not set up on the server yet/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Connect my Google Calendar/ })).toBeNull();
  });

  it('connected, offers her Sync and Disconnect, and never remove', async () => {
    const onSync = vi.fn();
    render(<AlarmsPanel status={hers(own({ state: 'connected', email: 'her@example.com' }),
      { can_sync: true, authorized: true, alarms: [alarm] })} onSync={onSync} onDelete={() => {}} />);
    open();
    expect(await screen.findByText(/Connected as her@example.com/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Sync alarms' }));
    expect(onSync).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Disconnect my calendar' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Remove the alarm/ })).toBeNull();
  });

  it('asks before disconnecting, then disconnects', async () => {
    const onDisconnect = vi.fn(() => Promise.resolve());
    render(<AlarmsPanel status={hers(own({ state: 'connected' }), { can_sync: true, authorized: true })}
      onSync={() => {}} onDelete={() => {}} onDisconnect={onDisconnect} />);
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Disconnect my calendar' }));
    expect(onDisconnect).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Keep it' }));
    expect(onDisconnect).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect my calendar' }));
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }));
    expect(onDisconnect).toHaveBeenCalledTimes(1);
  });

  it('expired, offers Reconnect and Disconnect, and no Sync', async () => {
    render(<AlarmsPanel status={hers(own({ state: 'expired', message: 'Google ended the connection to your calendar.' }))}
      onSync={() => {}} onDelete={() => {}} />);
    open();
    expect(await screen.findByText(/Google ended the connection/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Reconnect my Google Calendar' }).getAttribute('href'))
      .toBe('/auth/my-calendar/start');
    expect(screen.queryByRole('button', { name: 'Sync alarms' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Disconnect my calendar' })).toBeInTheDocument();
  });
});
