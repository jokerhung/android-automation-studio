'use client';

import { useEffect, useRef, useState, type DragEvent } from 'react';
import { useAppPreferences } from '@/app/providers';
import { testPlanApi } from './api';
import { formatSize } from './logic';
import { ErrorBox, message, Tally } from './shared';
import type { Apk, AppSource, BetweenCases, Device, Profile, Run } from './types';

export type RunSettings = {
  device: string;
  profile: Profile;
  video: boolean;
  source: AppSource;
  packageName: string;
  between: BetweenCases;
  grant: boolean;
};

/** Uploads as soon as a file is chosen; the page keeps the result for re-runs. */
export function useApkUpload() {
  const [apk, setApk] = useState<Apk | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [fileName, setFileName] = useState('');
  const [error, setError] = useState('');
  const [config, setConfig] = useState({ enabled: true, max_bytes: 500 * 1024 * 1024 });
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    const own = new AbortController();
    testPlanApi.apkConfig(own.signal).then(setConfig, () => undefined);
    return () => { own.abort(); controller.current?.abort(); };
  }, []);

  const choose = async (file: File, refuse: { type: string; size: string }) => {
    controller.current?.abort();
    setApk(null);
    setProgress(null);
    if (!file.name.toLowerCase().endsWith('.apk')) { setError(refuse.type); return; }
    if (file.size > config.max_bytes) { setError(refuse.size); return; }
    const own = new AbortController();
    controller.current = own;
    setError('');
    setFileName(file.name);
    setProgress(0);
    try {
      const result = await testPlanApi.uploadApk(file, value => { if (!own.signal.aborted) setProgress(value); }, own.signal);
      if (!own.signal.aborted) { setApk(result); setProgress(null); }
    } catch (reason) {
      if (!own.signal.aborted) { setError(message(reason)); setProgress(null); }
    }
  };
  const clear = () => { controller.current?.abort(); setApk(null); setProgress(null); setError(''); };
  return { apk, progress, fileName, error, config, choose, clear };
}

type Upload = ReturnType<typeof useApkUpload>;

function AppInput({ settings, upload, disabled, onChange }: {
  settings: RunSettings; upload: Upload; disabled: boolean; onChange(patch: Partial<RunSettings>): void;
}) {
  const { t } = useAppPreferences();
  const input = useRef<HTMLInputElement>(null);
  const limit = formatSize(upload.config.max_bytes);
  const choose = (file: File | undefined) => {
    if (file && !disabled) void upload.choose(file, { type: t('tp.apk.wrongType'), size: t('tp.apk.tooLarge', { size: limit }) });
  };
  const drop = (event: DragEvent) => { event.preventDefault(); choose(event.dataTransfer.files[0]); };

  if (settings.source === 'none') return <p className="tpMuted">{t('tp.app.noneHint')}</p>;
  if (settings.source === 'package') {
    return (
      <div className="tpRow">
        <label>Package
          <input type="text" className="tpPackage" value={settings.packageName} disabled={disabled} placeholder="com.example.app"
            spellCheck={false} autoCapitalize="off" onChange={event => onChange({ packageName: event.target.value.trim() })} />
        </label>
        <span className="tpMuted">{t('tp.app.packageHint')}</span>
      </div>
    );
  }
  if (!upload.config.enabled) return <p className="tpWarning">{t('tp.apk.disabled')}</p>;
  return (
    <>
      <div className="tpDrop" onDragOver={event => event.preventDefault()} onDrop={drop}>
        <input ref={input} type="file" accept=".apk" className="tpHidden" aria-label={t('tp.apk.file')} tabIndex={-1}
          onChange={event => { choose(event.target.files?.[0]); event.target.value = ''; }} />
        {upload.progress !== null ? (
          <>
            <b>{t('tp.apk.uploading', { name: upload.fileName })}</b>
            <progress max={100} value={upload.progress} aria-label={t('tp.apk.uploadProgress')} />
            <span>{upload.progress}%</span>
            <button type="button" onClick={upload.clear}>{t('tp.cancel')}</button>
          </>
        ) : upload.apk ? (
          <>
            <div>
              <b>{upload.apk.label ?? upload.apk.package}</b> · {upload.apk.package}<br />
              <span className="tpMuted">
                {upload.apk.filename} · {t('tp.apk.version', { version: `${upload.apk.version_name ?? '?'} (${upload.apk.version_code ?? '?'})` })} · {formatSize(upload.apk.size)}
              </span>
            </div>
            <label><input type="checkbox" checked={settings.grant} disabled={disabled} onChange={event => onChange({ grant: event.target.checked })} />{t('tp.apk.grant')}</label>
            <button type="button" disabled={disabled} onClick={() => input.current?.click()}>{t('tp.apk.other')}</button>
          </>
        ) : (
          <>
            <button type="button" disabled={disabled} onClick={() => input.current?.click()}>{t('tp.apk.choose')}</button>
            <span className="tpMuted">{t('tp.apk.hint', { size: limit })}</span>
          </>
        )}
      </div>
      <ErrorBox text={upload.error} />
    </>
  );
}

export function RunForm({ settings, devices, usedBy, upload, disabled, onChange }: {
  settings: RunSettings;
  devices: Device[];
  /** Device serial -> the other suite running on it. */
  usedBy: ReadonlyMap<string, string>;
  upload: Upload;
  disabled: boolean;
  onChange(patch: Partial<RunSettings>): void;
}) {
  const { t } = useAppPreferences();
  return (
    <>
      <div className="tpRow">
        <label>{t('tp.device')}
          <select value={settings.device} disabled={disabled} onChange={event => onChange({ device: event.target.value })}>
            <option value="">{t('tp.chooseDevice')}</option>
            {devices.map(device => (
              <option key={device.serial} value={device.serial}>
                {device.model || device.serial} · {device.serial}
                {usedBy.has(device.serial) ? ` — ${t('tp.deviceRunningShort', { suite: usedBy.get(device.serial) })}`
                  : device.state !== 'device' ? ` — ${device.state}` : device.is_busy ? ` — ${t('tp.deviceBusy')}` : ''}
              </option>
            ))}
          </select>
        </label>
        <label>Mode
          <select value={settings.profile} disabled={disabled} onChange={event => onChange({ profile: event.target.value === 'pro' ? 'pro' : 'flash' })}>
            <option value="flash">Flash</option>
            <option value="pro">Pro</option>
          </select>
        </label>
        <label><input type="checkbox" checked={settings.video} disabled={disabled} onChange={event => onChange({ video: event.target.checked })} />{t('tp.recordVideo')}</label>
        <span className="tpBadge">{t(settings.profile === 'pro' ? 'tp.source.checker' : 'tp.source.agent')}</span>
      </div>
      <fieldset className="tpChoices" disabled={disabled}>
        <legend>{t('tp.app')}</legend>
        {(['none', 'package', 'apk'] as const).map(source => (
          <label key={source}>
            <input type="radio" name="appSource" checked={settings.source === source}
              onChange={() => onChange(source === 'none' ? { source, between: 'keep' } : { source })} />
            {t(`tp.app.${source}`)}
          </label>
        ))}
      </fieldset>
      <AppInput settings={settings} upload={upload} disabled={disabled} onChange={onChange} />
      <fieldset className="tpChoices" disabled={disabled}>
        <legend>{t('tp.between')}</legend>
        {(['keep', 'kill'] as const).map(between => (
          <label key={between}>
            <input type="radio" name="between" checked={settings.between === between}
              disabled={between === 'kill' && settings.source === 'none'} onChange={() => onChange({ between })} />
            {t(`tp.between.${between}`)}
          </label>
        ))}
        <span className="tpMuted">{t(`tp.between.${settings.between}Hint`)}</span>
      </fieldset>
    </>
  );
}

/** How long an installation may take before the phone's screen deserves a look. */
const SLOW_INSTALL_MS = 20_000;

export function RunProgress({ run, showScreen, onShowScreen }: {
  run: Run; showScreen: boolean; onShowScreen(show: boolean): void;
}) {
  const { t } = useAppPreferences();
  const [slow, setSlow] = useState(false);
  const installing = run.phase === 'installing';
  useEffect(() => {
    setSlow(false);
    if (!installing) return undefined;
    const timer = window.setTimeout(() => setSlow(true), SLOW_INSTALL_MS);
    return () => window.clearTimeout(timer);
  }, [installing, run.id]);

  return (
    <div className="tpProgress">
      {run.status === 'failed' && (
        <p className="tpNote" data-kind="error" role="alert"><b>{t('tp.run.failed')}</b> {run.error}</p>
      )}
      {run.phase === 'waiting_device' && <p className="tpNote" data-kind="warning">{t('tp.run.waitingDevice')}</p>}
      {installing && (
        <div className="tpNote">
          <b>{t('tp.run.installing', { name: run.apk_filename, device: run.device_serial })}</b>
          <progress aria-label={t('tp.run.installingLabel')} />
          {slow && <span className="tpMuted">{t('tp.run.installSlow')}</span>}
        </div>
      )}
      <div className="tpProgressLine">
        <span role="status"><b>{t(`tp.run.${run.status}`)}: {run.done}/{run.total}</b></span>
        <Tally tally={run.tally} />
        <label><input type="checkbox" checked={showScreen} onChange={event => onShowScreen(event.target.checked)} />{t('tp.showScreen')}</label>
      </div>
      <progress max={run.total} value={run.done} aria-label={t('tp.progress')} />
    </div>
  );
}
