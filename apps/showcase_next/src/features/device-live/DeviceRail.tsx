'use client';

import type { HardwareButton } from '@expo/hub-client';
import { Camera, ChevronLeft, Home, Maximize, Minimize, Power, Smartphone, Square } from 'lucide-react';
import type { ReactNode } from 'react';
import { liveMessages } from './messages';

type Props = {
  language: 'en' | 'vi';
  /** Locks only the buttons that reach the phone. */
  inputDisabled: boolean;
  streaming: boolean;
  framed: boolean;
  fullscreen: boolean;
  onPress: (button: HardwareButton) => void;
  onScreenshot: () => void;
  onToggleFrame: () => void;
  onToggleFullscreen: () => void;
};

function RailButton({ label, disabled, pressed, onClick, children }: {
  label: string; disabled?: boolean; pressed?: boolean; onClick: () => void; children: ReactNode;
}) {
  return (
    <button type="button" className="deviceRailButton" aria-label={label} title={label}
      aria-pressed={pressed} disabled={disabled} onClick={onClick}>
      {children}
    </button>
  );
}

export function DeviceRail(props: Props) {
  const text = liveMessages[props.language];
  const { inputDisabled, onPress } = props;
  return (
    <div className="deviceRail">
      <div className="deviceRailPill" role="toolbar" aria-orientation="vertical" aria-label={text.buttons}>
        <RailButton label={text.home} disabled={inputDisabled} onClick={() => onPress('home')}><Home aria-hidden /></RailButton>
        <RailButton label={text.back} disabled={inputDisabled} onClick={() => onPress('back')}><ChevronLeft aria-hidden /></RailButton>
        <RailButton label={text.recents} disabled={inputDisabled} onClick={() => onPress('recents')}><Square aria-hidden /></RailButton>
        <span className="deviceRailDivider" aria-hidden />
        <RailButton label={text.power} disabled={inputDisabled} onClick={() => onPress('power')}><Power aria-hidden /></RailButton>
        <RailButton label={text.screenshot} disabled={!props.streaming} onClick={props.onScreenshot}><Camera aria-hidden /></RailButton>
        <span className="deviceRailDivider" aria-hidden />
        <RailButton label={text.phoneFrame} pressed={props.framed} onClick={props.onToggleFrame}><Smartphone aria-hidden /></RailButton>
        <RailButton label={props.fullscreen ? text.exitFullscreen : text.fullscreen} onClick={props.onToggleFullscreen}>
          {props.fullscreen ? <Minimize aria-hidden /> : <Maximize aria-hidden />}
        </RailButton>
      </div>
    </div>
  );
}
