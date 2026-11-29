'use client';

import { useCallback, useEffect, useRef, useState, type CSSProperties, type SyntheticEvent } from 'react';
import { Brain, Play, Square, Zap } from 'lucide-react';
import { useAppPreferences } from '@/app/providers';
import { Button } from '@/components/ui/button';
import { Dialog } from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import type { TranslationKey } from '@/lib/i18n/catalogs';
import { farmApi } from './api';
import { FarmTile } from './farm-tile';
import {
  batchIsActive, clampParallel, DEFAULT_PAGE_SIZE, DEFAULT_PARALLEL, isSelectable, MAX_BATCH_DEVICES,
  MAX_PARALLEL, PAGE_SIZE_KEY, PAGE_SIZES, pageColumns, pageCount, PARALLEL_WARNING_ABOVE, parsePageSize, tileDevices,
} from './logic';
import type { FarmBatch, FarmDevice, ItemStatus, NewBatch, VerificationLevel, Verdict } from './types';
import './phone-farm.css';

export const BATCH_POLL_MS = 2_000;
export const DEVICE_POLL_MS = 5_000;

const COUNT_ORDER: ItemStatus[] = ['completed', 'failed', 'rejected', 'cancelled', 'interrupted', 'dispatched', 'waiting'];
const VERDICT_ORDER: Verdict[] = ['passed', 'failed', 'unverified'];
const LEVELS: VerificationLevel[] = ['off', 'final', 'checkpoints', 'strict'];

/** Runs `read` now and then every `interval`, never overlapping, and not while the tab is hidden. */
function usePoll(read: (signal: AbortSignal) => Promise<void>, interval: number) {
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    const run = async (first: boolean) => {
      if (first || !document.hidden) await read(controller.signal);
      if (!controller.signal.aborted) timer = window.setTimeout(() => void run(false), interval);
    };
    void run(true);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [read, interval]);
}

const message = (reason: unknown) => (reason instanceof Error ? reason.message : String(reason));

export function PhoneFarmPage() {
  const { t } = useAppPreferences();
  const [devices, setDevices] = useState<FarmDevice[]>([]);
  const [batch, setBatch] = useState<FarmBatch | null>(null);
  const [serverLimit, setServerLimit] = useState(0);
  const [loadError, setLoadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [goal, setGoal] = useState('');
  const [profile, setProfile] = useState<'flash' | 'pro'>('flash');
  const [level, setLevel] = useState<VerificationLevel | ''>('');
  const [parallel, setParallel] = useState(String(DEFAULT_PARALLEL));
  // Deliberately not remembered: every visit starts without saving video.
  const [recordVideo, setRecordVideo] = useState(false);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);
  const [page, setPage] = useState(0);
  const [showScreens, setShowScreens] = useState(true);
  const [screenOverrides, setScreenOverrides] = useState<ReadonlyMap<string, boolean>>(new Map());
  const [confirming, setConfirming] = useState<NewBatch | null>(null);
  const [submitting, setSubmitting] = useState(false);
  // A poll that started before an action must not undo what the action showed.
  const batchRevision = useRef(0);

  // Read after the first render, so the prerendered page matches.
  useEffect(() => {
    try { setPageSize(parsePageSize(localStorage.getItem(PAGE_SIZE_KEY))); } catch { /* storage is optional */ }
  }, []);

  const readDevices = useCallback(async (signal: AbortSignal) => {
    try {
      const result = await farmApi.devices(signal);
      if (!signal.aborted) { setDevices(result.devices); setLoadError(''); }
    } catch (reason) {
      if (!signal.aborted) setLoadError(message(reason));
    }
  }, []);

  const readBatch = useCallback(async (signal: AbortSignal) => {
    const revision = batchRevision.current;
    try {
      const result = await farmApi.current(signal);
      if (signal.aborted || revision !== batchRevision.current) return;
      setBatch(result.batch);
      setServerLimit(result.server_concurrency_limit);
    } catch (reason) {
      if (!signal.aborted) setLoadError(message(reason));
    }
  }, []);

  usePoll(readDevices, DEVICE_POLL_MS);
  usePoll(readBatch, BATCH_POLL_MS);

  const tiles = tileDevices(devices, batch);
  const selectable = tiles.filter(isSelectable);
  // A selected device that left or went offline is not part of the next run.
  const chosen = selectable.filter(device => selected.has(device.serial)).map(device => device.serial);
  const pages = pageCount(tiles.length, pageSize);
  const current = Math.min(page, pages - 1);
  useEffect(() => { if (page !== current) setPage(current); }, [page, current]);
  const visible = tiles.slice(current * pageSize, (current + 1) * pageSize);
  const items = new Map((batch?.items ?? []).map(item => [item.device_serial, item]));
  const active = batchIsActive(batch);
  const parallelNumber = clampParallel(Number(parallel), chosen.length);
  const canRun = Boolean(goal.trim()) && chosen.length > 0 && chosen.length <= MAX_BATCH_DEVICES && !active && !submitting;

  const select = (serials: string[], on: boolean) => setSelected(previous => {
    const next = new Set(previous);
    for (const serial of serials) { if (on) next.add(serial); else next.delete(serial); }
    return next;
  });
  const changePageSize = (value: string) => {
    const size = parsePageSize(value);
    setPageSize(size);
    try { localStorage.setItem(PAGE_SIZE_KEY, String(size)); } catch { /* storage is optional */ }
  };

  const ask = (event: SyntheticEvent) => {
    event.preventDefault();
    if (!canRun) return;
    setActionError('');
    setConfirming({
      goal: goal.trim(),
      device_serials: chosen,
      max_parallel: parallelNumber,
      profile,
      record_video: recordVideo,
      ...(profile === 'pro' && level ? { verification_level: level } : {}),
    });
  };

  const act = async (action: () => Promise<FarmBatch>) => {
    setSubmitting(true);
    setActionError('');
    batchRevision.current += 1;
    try {
      const result = await action();
      batchRevision.current += 1;
      setBatch(result);
    } catch (reason) {
      setActionError(message(reason));
    } finally {
      setSubmitting(false);
    }
  };
  const run = () => {
    const request = confirming;
    setConfirming(null);
    if (request) void act(() => farmApi.create(request));
  };

  const summary = batch && [
    ...COUNT_ORDER.filter(status => batch.counts[status]).map(status => `${batch.counts[status]} ${t(`farm.item.${status}`).toLowerCase()}`),
  ].join(' · ');
  const verdictSummary = batch && VERDICT_ORDER.filter(verdict => batch.verdicts[verdict])
    .map(verdict => `${batch.verdicts[verdict]} ${t(`farm.verdict.${verdict}`).toLowerCase()}`).join(' · ');

  return (
    <main className="farmPage">
      <header className="farmHeader">
        <h1 className="eyebrow">PHONE FARM</h1>
      </header>

      {/* noValidate: the page clamps the parallel count itself. The browser would otherwise
          silently refuse the default of 2 while only one device is selected. */}
      <form className={'farmRun homeComposer card' + (profile === 'pro' ? ' pro' : '')} noValidate onSubmit={ask}>
        <label className="sr-only" htmlFor="farm-prompt">{t('farm.prompt')}</label>
        <Textarea id="farm-prompt" value={goal} rows={3} placeholder={t('farm.promptPlaceholder')}
          onChange={event => setGoal(event.target.value)}
          onKeyDown={event => { if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') ask(event); }} />
        <div className="homeActions farmRunRow">
          <div className="segmented" role="group" aria-label={t('home.executionMode')}>
            <Button variant="ghost" type="button" className={profile === 'flash' ? 'selected' : ''} aria-pressed={profile === 'flash'}
              onClick={() => setProfile('flash')} title={t('home.flashTitle')}><Zap size={16} /> {t('home.flash')}</Button>
            <Button variant="ghost" type="button" className={profile === 'pro' ? 'selected' : ''} aria-pressed={profile === 'pro'}
              onClick={() => setProfile('pro')} title={t('home.proTitle')}><Brain size={16} /> {t('home.pro')}</Button>
          </div>
          {profile === 'pro' && (
            <label>{t('farm.level')}
              <select value={level} onChange={event => setLevel(LEVELS.find(item => item === event.target.value) ?? '')}>
                <option value="">{t('farm.level.default')}</option>
                {LEVELS.map(item => <option key={item} value={item}>{t(`farm.level.${item}`)}</option>)}
              </select>
            </label>
          )}
          <label>{t('farm.parallel')}
            {/* The wanted number is kept as typed, whatever is selected now; the run caps it. */}
            <input type="number" inputMode="numeric" min={1} max={MAX_PARALLEL}
              value={parallel} onChange={event => setParallel(event.target.value)}
              onBlur={() => setParallel(String(clampParallel(Number(parallel), MAX_PARALLEL)))} />
          </label>
          <label>
            <input type="checkbox" checked={recordVideo} onChange={event => setRecordVideo(event.target.checked)} />
            {t('farm.recordVideo')}
          </label>
          {batch && (
            <section className="farmBatch" aria-label={t('farm.batch')}>
              <strong>{t(`farm.batchStatus.${batch.status}` as TranslationKey)}</strong>
              <span role="status">{summary}{verdictSummary ? ` — ${verdictSummary}` : ''}</span>
              {batch.record_video && <span className="farmVideoNote">{t('farm.batch.video')}</span>}
            </section>
          )}
          {/* One place for Run and Stop. Two keys: the click that stops must never turn into a submit. */}
          {batch && active
            ? <Button key="stop" variant="ghost" type="button" className="primary farmStop"
                disabled={submitting || batch.status === 'stopping'}
                onClick={() => void act(() => farmApi.stop(batch.id))}><Square size={16} />{t('farm.stop')}</Button>
            : <Button key="run" variant="ghost" type="submit" className="primary" disabled={!canRun}><Play size={16} />{t('home.runTask')}</Button>}
        </div>
        {parallelNumber > PARALLEL_WARNING_ABOVE && <p className="farmWarning">{t('farm.parallelWarning', { limit: PARALLEL_WARNING_ABOVE })}</p>}
        {serverLimit > 0 && <p className="farmWarning">{t('farm.serverLimit', { limit: serverLimit })}</p>}
        {chosen.length > MAX_BATCH_DEVICES && <p className="farmWarning">{t('farm.tooManyDevices', { limit: MAX_BATCH_DEVICES })}</p>}
      </form>

      {actionError && <p role="alert" className="farmError">{actionError}</p>}
      {loadError && <p role="alert" className="farmError">{loadError}</p>}

      <div className="farmToolbar">
        <button type="button" onClick={() => select(visible.filter(isSelectable).map(device => device.serial), true)}>{t('farm.selectPage')}</button>
        <button type="button" onClick={() => select(selectable.map(device => device.serial), true)}>{t('farm.selectAll')}</button>
        <button type="button" onClick={() => setSelected(new Set())}>{t('farm.clear')}</button>
        <label>
          <input type="checkbox" checked={showScreens} onChange={event => { setShowScreens(event.target.checked); setScreenOverrides(new Map()); }} />
          {t('farm.showAllScreens')}
        </label>
        <span className="farmSelected">{t('farm.selected', { count: chosen.length, total: selectable.length })}</span>
        {/* Page size and pager wrap together, at the right. */}
        <div className="farmPaging">
          <label>{t('farm.pageSize')}
            <select value={pageSize} onChange={event => changePageSize(event.target.value)}>
              {PAGE_SIZES.map(size => <option key={size} value={size}>{size}</option>)}
            </select>
          </label>
          <nav className="farmPager" aria-label={t('farm.pages')}>
            <button type="button" disabled={current === 0} onClick={() => setPage(current - 1)}>‹ <span className="farmPagerWord">{t('farm.previous')}</span></button>
            <span>{t('farm.pageOf', { page: current + 1, pages })}</span>
            <button type="button" disabled={current >= pages - 1} onClick={() => setPage(current + 1)}><span className="farmPagerWord">{t('farm.next')}</span> ›</button>
          </nav>
        </div>
      </div>

      {tiles.length === 0
        ? <p className="farmEmpty">{t('farm.noDevices')}</p>
        : (
          <ul className="farmGrid" style={{ '--farm-columns': pageColumns(pageSize) } as CSSProperties}>
            {visible.map(device => (
              <FarmTile
                key={device.serial}
                device={device}
                item={items.get(device.serial)}
                selected={selected.has(device.serial)}
                showScreen={screenOverrides.get(device.serial) ?? showScreens}
                onSelect={on => select([device.serial], on)}
                onShowScreen={show => setScreenOverrides(previous => new Map(previous).set(device.serial, show))}
              />
            ))}
          </ul>
        )}

      <Dialog open={confirming !== null} title={t('farm.confirm.title')} onClose={() => setConfirming(null)}>
        {confirming && (
          <>
            <p>{t('farm.confirm.summary', {
              count: confirming.device_serials.length,
              parallel: confirming.max_parallel,
              profile: confirming.profile === 'pro' ? 'Pro' : 'Flash',
            })}</p>
            <p>{t(confirming.record_video ? 'farm.confirm.video' : 'farm.confirm.noVideo')}</p>
            <blockquote className="farmConfirmGoal">{confirming.goal}</blockquote>
            <p>{t('farm.confirm.cost')}</p>
            <div className="farmDialogActions">
              <button type="button" onClick={() => setConfirming(null)}>{t('farm.confirm.cancel')}</button>
              <button type="button" className="farmRunButton" onClick={run}>{t('farm.confirm.run')}</button>
            </div>
          </>
        )}
      </Dialog>
    </main>
  );
}
