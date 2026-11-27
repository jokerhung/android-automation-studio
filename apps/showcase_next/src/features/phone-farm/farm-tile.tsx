'use client';

import Link from 'next/link';
import { useAppPreferences } from '@/app/providers';
import { DeviceLiveView } from '@/features/device-live/DeviceLiveView';
import type { TranslationKey } from '@/lib/i18n/catalogs';
import { detailSession, isSelectable, type FarmTileDevice } from './logic';
import type { FarmItem } from './types';

/** The Remote Phone page restores the device saved under this key. */
const REMOTE_DEVICE_KEY = 'aas.remote.device';

type Props = {
  device: FarmTileDevice;
  item: FarmItem | undefined;
  selected: boolean;
  showScreen: boolean;
  onSelect(selected: boolean): void;
  onShowScreen(show: boolean): void;
};

export function FarmTile({ device, item, selected, showScreen, onSelect, onShowScreen }: Props) {
  const { t, preferences } = useAppPreferences();
  const name = device.model || device.serial;
  const selectable = isSelectable(device);
  const session = detailSession(device, item);
  // The batch result is the news; without one the device's own state is.
  const status: TranslationKey = item
    ? `farm.item.${item.status}`
    : !selectable
      ? device.state === 'unauthorized' ? 'farm.device.unauthorized'
        : device.state === 'offline' ? 'farm.device.offline' : 'farm.device.disconnected'
      : device.is_busy ? 'farm.device.busy' : 'farm.device.idle';
  const reason = item?.error ?? item?.verdict_detail ?? null;

  return (
    <li className="farmTile" data-serial={device.serial} data-selected={selected}>
      <label className="farmTileTitle">
        <input
          type="checkbox"
          checked={selected}
          disabled={!selectable && !selected}
          onChange={event => onSelect(event.target.checked)}
          aria-label={t('farm.selectDevice', { device: `${name} ${device.serial}` })}
        />
        <span><strong>{name}</strong><small>{device.serial}</small></span>
      </label>
      <div className="farmTileScreen">
        {showScreen && selectable
          ? <DeviceLiveView serial={device.serial} viewOnly language={preferences.language} />
          : <p>{selectable ? t('farm.screenOff') : t(status)}</p>}
      </div>
      <div className="farmTileStatus">
        <span className="farmChip" data-kind={item?.status ?? (selectable ? 'device' : 'off')}>{t(status)}</span>
        {item?.verdict && (
          <span className="farmChip" data-kind={`verdict-${item.verdict}`}>{t(`farm.verdict.${item.verdict}`)}</span>
        )}
      </div>
      {reason && <p className="farmTileReason" title={reason}>{reason}</p>}
      <div className="farmTileActions">
        <label>
          <input type="checkbox" checked={showScreen} onChange={event => onShowScreen(event.target.checked)} />
          {t('farm.showScreen')}
        </label>
        {selectable && (
          <Link
            href="/remote/"
            onClick={() => { try { localStorage.setItem(REMOTE_DEVICE_KEY, device.serial); } catch { /* storage is optional */ } }}
          >{t('farm.control')}</Link>
        )}
        {session && <Link href={`/workspace/?session=${encodeURIComponent(session)}`}>{t('farm.details')}</Link>}
      </div>
    </li>
  );
}
