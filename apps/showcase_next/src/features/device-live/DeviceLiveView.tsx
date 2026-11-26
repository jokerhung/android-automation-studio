'use client';

import dynamic from 'next/dynamic';
import type { DeviceLiveProps } from './HubViewer';
import { liveMessages } from './messages';

// WebCodecs exists only in the browser, and the decoder code stays out of the
// first load of pages that never open a live screen.
const HubViewer = dynamic(() => import('./HubViewer'), {
  ssr: false,
  loading: () => <p className="deviceLiveLoading" role="status">{liveMessages.en.connecting}</p>,
});

export function DeviceLiveView(props: DeviceLiveProps) {
  return <HubViewer key={props.serial} {...props} />;
}

export type { DeviceLiveProps };
